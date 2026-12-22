"""One morning summary per Paris day, using only observations from this collection."""
from datetime import datetime
import logging
import time
from zoneinfo import ZoneInfo

import httpx

from app.collectors.base import JsonClient
from app.collectors.factory import sources
from app.repositories.database import collection_lock, connection
from app.repositories.jobs import Jobs
from app.services.pipeline import collect_sources

PARIS = ZoneInfo("Europe/Paris")
LOG = logging.getLogger(__name__)


def refresh(path, settings, *, transport=None):
    seen = set()
    good = total = 0
    with collection_lock(path), connection(path) as db, httpx.Client(
        transport=transport, timeout=httpx.Timeout(15, connect=5),
        headers={"Accept": "application/json", "User-Agent": "StageHunterAI/0.0.7"},
    ) as client:
        for run in collect_sources(Jobs(db), sources(settings, JsonClient(client))):
            total += 1
            good += run["status"] == "success"
            seen.update(row[0] for row in db.execute("""
                SELECT DISTINCT s.job_id FROM source_observations o
                JOIN job_sources s ON s.id=o.job_source_id
                WHERE o.run_id=? AND o.observation='seen' AND s.authoritative=1
            """, (run["id"],)))
    if not good:
        raise RuntimeError("No successful feeds")
    return seen, good, total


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


def message(rows, good=None, total=None):
    from app.telegram import clean, button
    text = ["StageHunter · Впервые замечены за 72 часа"]
    keys = []
    if good is not None:
        text.append(f"Источники без ошибок · {good}/{total}")
    if not rows:
        text.append("Новых вариантов для утренней подборки нет.")
    for i, row in enumerate(rows, 1):
        label = "проверить" if row.view == "review" else "подборка"
        text.append(f"\n{i}. {clean(row.title)[:110]} · {clean(row.company)[:55]}\n"
                    f"{row.score}/100 · {label} · #{row.id}")
        if row.url.startswith("https://") and len(row.url) <= 1200 and not any(c.isspace() for c in row.url):
            keys.append([{"text": f"{i}. {clean(row.company)[:40]} ↗", "url": row.url}])
    keys.append([button("Новые", "new"), button("Меню", "start")])
    return dict(text="\n".join(text), reply_markup={"inline_keyboard": keys})


def deliver(feed, day, result, api):
    from app.telegram import ApiError
    seen, good, total = result
    rows = candidates(feed, seen)
    payload = message(rows, good, total)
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

    def tick(self, api, now=None):
        from app.telegram import ApiError
        local = (now or datetime.now(PARIS)).astimezone(PARIS)
        day = local.date().isoformat()
        if local.hour < 8 or not self.feed.get("owner") or time.monotonic() < self.retry_at:
            return
        if self.feed.db.execute("SELECT 1 FROM digest_days WHERE day=?", (day,)).fetchone():
            return
        if self.task is None:
            self.task = self.pool.submit(refresh, self.path, self.feed.settings)
            self.day = day
        elif self.task.done():
            task, self.task = self.task, None
            if self.day != day:
                return
            try:
                result = task.result()
                deliver(self.feed, day, result, api)
                print("StageHunter digest sent", day, flush=True)
            except Exception as exc:
                delay = max(900, exc.delay if isinstance(exc, ApiError) else 0)
                self.retry_at = time.monotonic() + delay
                LOG.warning("Daily job failed (%s). Check runs and digest status.", type(exc).__name__)
