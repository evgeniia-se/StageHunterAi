"""One morning summary per Paris day, using only observations from this collection."""
from datetime import datetime
import logging
import time
from zoneinfo import ZoneInfo

import httpx

from app import __version__
from app.collectors.base import JsonClient
from app.collectors.factory import sources
from app.repositories.database import collection_lock, connection
from app.repositories.jobs import Jobs
from app.services.pipeline import collect_sources
from app.services import analysis
from app.matching.requirements import summary

PARIS = ZoneInfo("Europe/Paris")
LOG = logging.getLogger(__name__)


def refresh(path, settings, *, transport=None):
    seen = set()
    good = total = direct_ok = 0
    with collection_lock(path), connection(path) as db, httpx.Client(
        transport=transport, timeout=httpx.Timeout(15, connect=5),
        headers={"Accept": "application/json", "User-Agent": f"StageHunterAI/{__version__}"},
    ) as client:
        for run in collect_sources(Jobs(db), sources(settings, JsonClient(client))):
            total += 1
            good += run["status"] == "success"
            if run["provider"] != "adzuna" and run["status"] == "success":
                direct_ok += 1
            seen.update(row[0] for row in db.execute("""
                SELECT DISTINCT s.job_id FROM source_observations o
                JOIN job_sources s ON s.id=o.job_source_id
                WHERE o.run_id=? AND o.observation='seen' AND s.authoritative=1
            """, (run["id"],)))
    if not direct_ok:
        raise RuntimeError("No successful employer feeds")
    return seen, good, total


def prepare(path, settings, profile):
    """Run HTTP outside the polling thread, recheck current marks at delivery."""
    result = refresh(path, settings)
    if analysis.Policy.from_env().enabled():
        try:
            from app.feed import Feed
            with connection(path) as db:
                feed = Feed(db, settings, profile)
                init(feed)
                for row in candidates(feed, result[0]):
                    outcome = analysis.analyze(db, feed.sources[row.id])
                    if outcome in ("failed", "offline", "memory", "missing", "busy"):
                        LOG.warning("Optional analysis failed, sending local matches.")
                        break
        except Exception as exc:
            LOG.warning("Optional analysis skipped (%s).", type(exc).__name__)
    return result


def candidates(feed, seen=None):
    feed.snapshot()
    sent = {r[0] for r in feed.db.execute("SELECT job_id FROM digest_jobs")}
    return [r for r in feed.select("new")
            if r.source_status == "active" and r.view in ("shortlist", "review")
            and r.role and r.id not in sent and (seen is None or r.id in seen)][:5]


def init(feed):
    feed.db.executescript("""
    CREATE TABLE IF NOT EXISTS digest_days(day TEXT PRIMARY KEY, state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS digest_jobs(job_id INTEGER PRIMARY KEY REFERENCES jobs(id), day TEXT NOT NULL);
    """)


def status(feed):
    init(feed)
    scheduled = getattr(feed, "daily_enabled", False)
    lines = ["Сбор в 08:00 по Парижу " + ("включён" if scheduled else "выключен")]
    policy = analysis.Policy.from_env()
    if feed.live_ai and policy.local:
        lines.append("ИИ · локально через Ollama · Qwen3 0.6B")
        count = feed.db.execute("SELECT COUNT(*) FROM local_analyses").fetchone()[0]
        lines.append(f"Сохранено локальных разборов · {count}")
    elif feed.live_ai and policy.enabled():
        today, month = analysis.usage(feed.db, analysis.today())
        lines.append(f"ИИ · запросов за день {today}/{policy.daily}, за месяц {month}/{policy.monthly} (UTC)")
        last = feed.db.execute("SELECT state FROM ai_attempts ORDER BY id DESC LIMIT 1").fetchone()
        if last and last[0] != "ok":
            lines.append("Последний ИИ-разбор не завершён. Обычная подборка работает.")
    else:
        lines.append("ИИ выключен · работает локальный подбор")
    latest = feed.db.execute("""
        SELECT day,state FROM digest_days ORDER BY day DESC LIMIT 1
    """).fetchone()
    if latest:
        label = "доставлена" if latest["state"] == "sent" else "доставка не подтверждена, проверь чат"
        lines.append(f"Подборка {latest['day']} · {label}")
    if scheduled and feed.get("daily_error"):
        lines.append(feed.get("daily_error"))
    runs = feed.db.execute("""
        SELECT provider,scope,status,started_at FROM collection_runs
        WHERE id IN (SELECT MAX(id) FROM collection_runs GROUP BY provider,scope)
        ORDER BY id DESC
    """).fetchall()
    if runs:
        failed = [r for r in runs if r["status"] != "success"]
        lines.append(f"Последний запуск · {runs[0]['started_at'][:16]} UTC")
        lines.append(f"Источники без ошибок при последней проверке · {len(runs)-len(failed)}/{len(runs)}")
        for r in failed[:6]:
            source = r["provider"] if r["provider"] == "adzuna" else r["scope"][:50]
            lines.append(f"{source} · {r['status']}")
    else:
        lines.append("Сбор ещё не запускался.")
    return "\n".join(lines)


def message(rows, good=None, total=None, *, feed=None):
    from app.telegram import clean, button
    text = ["StageHunter · Впервые замечены за 72 часа"]
    keys = []
    if good is not None:
        text.append(f"Источники без ошибок · {good}/{total}")
        if good < total:
            text.append("Проверены не все источники. Подробности в /status.")
    if not rows:
        text.append("Новых вариантов для утренней подборки нет.")
    for i, row in enumerate(rows, 1):
        label = "проверить" if row.view == "review" else "подборка"
        text.append(f"\n{i}. {clean(row.title)[:110]} · {clean(row.company)[:55]}\n"
                    f"{row.score}/100 · {label} · #{row.id}")
        if feed is not None:
            result = analysis.cached(feed.db, feed.sources[row.id])
            if result is not None:
                text.append(summary(result, feed.profile))
        actions = [button(f"{i}. Карточка", f"card:{row.id}")]
        if row.url.startswith("https://") and len(row.url) <= 1200 and not any(c.isspace() for c in row.url):
            actions.append({"text": f"{clean(row.company)[:40]} ↗", "url": row.url})
        keys.append(actions)
    keys.append([button("Новые", "new"), button("Меню", "start")])
    return dict(text="\n".join(text), reply_markup={"inline_keyboard": keys})


def deliver(feed, day, result, api):
    from app.telegram import ApiError
    seen, good, total = result
    rows = candidates(feed, seen)
    payload = message(rows, good, total, feed=feed)
    # Reserve before HTTP. A timeout may mean Telegram accepted the message.
    with feed.db:
        if not feed.db.execute("INSERT OR IGNORE INTO digest_days VALUES (?, 'pending')", (day,)).rowcount:
            return
        feed.db.executemany("INSERT INTO digest_jobs VALUES (?,?)", [(r.id, day) for r in rows])
    try:
        api("sendMessage", chat_id=int(feed.get("owner")), **payload)
    except ApiError as exc:
        if exc.code in (400, 401, 403, 404, 429):
            with feed.db:
                feed.db.execute("DELETE FROM digest_jobs WHERE day=?", (day,))
                feed.db.execute("DELETE FROM digest_days WHERE day=?", (day,))
        else:
            LOG.warning("Delivery uncertain for %s. Automatic repeat suppressed.", day)
        raise
    with feed.db:
        feed.db.execute("UPDATE digest_days SET state='sent' WHERE day=?", (day,))


class Morning:
    def __init__(self, feed, pool, path):
        init(feed)
        self.feed, self.pool, self.path = feed, pool, path
        self.task = None
        self.retry_at = 0
        self.retry_day = None

    def tick(self, api, now=None):
        from app.telegram import ApiError
        local = (now or datetime.now(PARIS)).astimezone(PARIS)
        day = local.date().isoformat()
        if local.hour < 8 or not self.feed.get("owner"):
            return
        if self.retry_day == day and time.monotonic() < self.retry_at:
            return
        if self.feed.db.execute("SELECT 1 FROM digest_days WHERE day=?", (day,)).fetchone():
            return
        if self.task is None:
            self.task = self.pool.submit(prepare, self.path, self.feed.settings, self.feed.profile)
            self.day = day
        elif self.task.done():
            task, self.task = self.task, None
            if self.day != day:
                return
            try:
                result = task.result()
                deliver(self.feed, day, result, api)
                self.feed.put("daily_error", "")
                print("StageHunter digest sent", day, flush=True)
            except Exception as exc:
                delay = max(900, exc.delay if isinstance(exc, ApiError) else 0)
                self.retry_day = day
                self.retry_at = time.monotonic() + delay
                error = "Сбой доставки" if isinstance(exc, ApiError) else "Сбой сбора"
                self.feed.put("daily_error", f"{day} · {error}. Проверь источники и чат.")
                LOG.warning("Daily job failed (%s). Check runs and digest status.", type(exc).__name__)
