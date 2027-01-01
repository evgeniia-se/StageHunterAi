"""Single-owner Telegram polling, no external job applications."""
from concurrent.futures import ThreadPoolExecutor
import getpass
import json
import os
import re
import secrets
import time
from urllib.parse import urlsplit

import httpx

from app import applications, cv, cv_flow
from app.matching.requirements import details, summary
from app.services import analysis
from app.feed import Feed, ACTIONS, TOPICS, VIEWS
from app.matching.profile import load_profile
from app.repositories.database import connection, collection_lock


def button(label, data):
    return {"text": label, "callback_data": data}


def pairs(items):
    return [items[i:i+2] for i in range(0, len(items), 2)]


HOME = [button("🏠 Меню", "start")]
MENU = pairs([button(label, key) for key, label in VIEWS.items()] +
             [button("Статистика", "stats"), button("Настройки", "settings"),
              button("Состояние", "status"), button("Помощь", "help"),
              button("🔍 ИИ-разбор", "analysis"), button("📥 Загрузить CV", "cv")])


def clean(text):
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", text)[:220]


def application_screen(feed, job_id, stage=None, revision=None):
    notice = ""
    if stage is not None:
        if not applications.change(feed.db, job_id, stage, expected=revision):
            notice = "Эта кнопка устарела. Ниже текущее состояние.\n"
        elif stage == "undo":
            return "Отметка снята. История сохранена.", [[button("К вакансии", f"card:{job_id}")], HOME]
        else:
            notice = "Этап сохранён.\n"
    feed.snapshot()
    row = feed.by_id.get(job_id)
    mark = feed.marks.get(job_id, {})
    if not row or not mark.get("applied"):
        return "Нет активной отметки. Открой вакансию заново.", [HOME]
    events = applications.history(feed.db, job_id)
    lines = [notice + f"#{job_id} · {clean(row.company)}", clean(row.title),
             "Последние события (UTC)"]
    lines.extend(f"{e['changed_at'][:16]} · {applications.LABELS[e['stage']]}" for e in events)
    prefix = f"stage:{job_id}:{mark['revision']}:"
    keys = pairs([button(label, prefix + code) for code, label in applications.STAGES.items()
                  if code != mark["stage"]])
    keys += [[button("Снять отметку", prefix + "undo")],
             [button("К вакансии", f"card:{job_id}"), button("Мои отклики", "applied")], HOME]
    return "\n".join(lines), keys


def analysis_screen(feed):
    """Review delivered cards without running any paid request on navigation."""
    from app.daily import init
    init(feed)
    policy = analysis.Policy.from_env()
    enabled = feed.live_ai and policy.enabled()
    lines = ["🔍 ИИ-разбор"]
    if enabled and policy.local:
        lines.append("Qwen3 0.6B работает на твоём компьютере. Без ключа и оплаты API.")
        lines.append("Открой карточку и нажми «Разобрать локально». Готовые разборы отмечены ✓.")
    elif enabled:
        used, monthly = analysis.usage(feed.db, analysis.today())
        lines.append(f"Запросы · {used}/{policy.daily} за день, {monthly}/{policy.monthly} за месяц")
        lines.append("Открой карточку, затем нажми «Разобрать с ИИ». Готовые разборы доступны без запроса.")
    else:
        lines.append("Новые запросы отключены. Для включения смени режим запуска в терминале.")
    if not os.path.isfile("config/candidate.local.json"):
        lines.append("Используется пример профиля. Укажи свои навыки в config/candidate.local.json.")
    latest = feed.db.execute("""
        SELECT MAX(d.day) FROM digest_days d JOIN digest_jobs j ON j.day=d.day
        WHERE d.state='sent'
    """).fetchone()[0]
    keys = []
    if latest:
        lines.append(f"\nПоследняя непустая подборка · {latest}")
        ids = [r[0] for r in feed.db.execute(
            "SELECT job_id FROM digest_jobs WHERE day=? ORDER BY job_id LIMIT 5", (latest,))]
        feed.snapshot()
        for job_id in ids:
            job = feed.sources.get(job_id)
            if job is None or feed.marks.get(job_id, {}).get("hidden"):
                continue
            ready = analysis.cached(feed.db, job) is not None
            if ready:
                label = "✓ Разбор"
            elif enabled and policy.allows(job):
                label = "Разобрать"
            else:
                label = "Карточка"
            action = "explain" if ready else "card"
            company = clean(job["company"])[:32]
            keys.append([button(f"{label} · {company} #{job_id}", f"{action}:{job_id}")])
    if not keys:
        lines.append("Открой раздел вакансий или избранное.")
    keys.extend([[button("Подборка", "jobs"), button("Сохранённые", "saved")], HOME])
    return "\n".join(lines), keys


def screen(feed, command):
    command = {"applications": "applied", "today": "new"}.get(command, command)
    if not re.fullmatch(r"[a-z0-9:]{1,64}", command):
        return "Открой меню заново.", [HOME]
    parts = command.split(":")
    view = parts[0]
    if command == "cv":
        return cv_flow.GUIDE, [HOME]
    cv_match = cv.COMMAND.fullmatch(command)
    if cv_match:
        if not getattr(feed, "live_cv", False):
            return "Адаптация CV доступна в личном боте.", [HOME]
        try:
            return cv.review(feed, cv_match, button)
        except (OSError, UnicodeError):
            return "Проверь кодировку UTF-8 и права доступа к папке cv.", [HOME]
    if command == "analysis":
        return analysis_screen(feed)
    if re.fullmatch(r"(explain|analyze):[1-9][0-9]{0,17}", command):
        job_id = int(parts[1])
        feed.snapshot(include=job_id)
        job = feed.sources.get(job_id)
        if not job:
            return "Вакансия не найдена.", [HOME]
        keys = [[button("К вакансии", f"card:{job_id}"), button("ИИ-разбор", "analysis")], HOME]
        if view == "analyze" and feed.live_ai:
            outcome = analysis.analyze(feed.db, job)
            if analysis.Policy.from_env().local and outcome in analysis.LOCAL_MESSAGES:
                return analysis.LOCAL_MESSAGES[outcome], keys
            if outcome == "limited":
                return "Лимит ИИ или повтор запроса за день. Доступна обычная карточка.", keys
            if outcome == "failed":
                return "ИИ не ответил или не подтвердил цитаты. Доступна обычная карточка.", keys
        result = analysis.cached(feed.db, job)
        if result is None:
            return "Нет разбора для этой версии вакансии. Проверь /status и настройки источника.", keys
        title = clean(job["title"])[:110]
        return f"#{job_id} · {title}\n" + details(result, feed.profile), keys
    if view == "help":
        return ("Для поиска открой /jobs или /today (впервые в базе за 72 ч).\n"
                "⭐ добавляет в /saved. Отправь заявку сама на сайте работодателя. "
                "«Откликнулась» только записывает дату.\n"
                "В /applications меняй этапы и смотри историю. "
                "/cv открывает загрузку и скачивание резюме. /analysis открывает ИИ-разбор. /status показывает состояние сбора и рассылки.", [HOME])
    if view == "status":
        from app.daily import status
        return status(feed), [HOME]
    if re.fullmatch(r"stage:[1-9][0-9]{0,17}", command):
        return application_screen(feed, int(parts[1]))
    if (re.fullmatch(r"stage:[1-9][0-9]{0,17}:[0-9]{1,18}:[a-z]+", command)
            and parts[3] in applications.LABELS):
        return application_screen(feed, int(parts[1]), parts[3], int(parts[2]))
    if view == "start":
        greeting = "StageHunter · Париж и Île-de-France\n"
        if getattr(feed, "daily_enabled", False) and not feed.db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
            return (greeting + "База пока пустая. Первый сбор в 08:00 по Парижу. "
                    "Если 08:00 уже прошло, он запустится автоматически. Проверь /status.", MENU)
        return greeting + "Выбери направление или открой подборку.", MENU
    if view in ("on", "off") and len(parts) == 2 and parts[1] in TOPICS:
        active = feed.enabled()
        (active.add if view == "on" else active.discard)(parts[1])
        feed.put("topics", json.dumps(sorted(active)))
        view = "settings"
    if view == "settings":
        active = feed.enabled()
        return ("Темы общей подборки. Отдельные разделы доступны всегда.",
                pairs([button(("✓ " if k in active else "○ ") + v,
                              ("off:" if k in active else "on:") + k)
                       for k, v in TOPICS.items()]) + [HOME])
    index = 0
    note = ""
    single = None
    if view in ACTIONS:
        if (len(parts) not in (4, 5) or parts[2] not in (*VIEWS, "card")
                or not re.fullmatch(r"[1-9][0-9]{0,17}", parts[1])
                or not parts[3].isdigit() or len(parts[3]) > 12
                or (len(parts) == 5 and not re.fullmatch(r"[0-9]{1,18}", parts[4]))):
            return "Открой меню заново.", [HOME]
        job_id = int(parts[1])
        revision = int(parts[4]) if len(parts) == 5 else None
        if not feed.mark(job_id, view, expected=revision):
            return "Кнопка устарела или запись не найдена.", [HOME]
        note = {"apply": "Отклик отмечен. Заявка не отправлялась.",
                "save": "Сохранено.", "hide": "Скрыто."}.get(view, "Обновлено.") + "\n"
        view, index = parts[2], int(parts[3])
        if view == "card":
            single = job_id
    elif len(parts) == 2 and parts[1].isdigit() and len(parts[1]) <= 18:
        if view == "card":
            single = int(parts[1])
        else:
            index = int(parts[1])
    feed.snapshot(include=single)
    if view == "stats":
        applied = feed.select("applied")
        lines = [f"В базе {len(feed.first)} · в подборке {len(feed.select('jobs'))}",
                 f"Впервые найдены за 72 ч {len(feed.select('new'))}",
                 f"Сохранено {len(feed.select('saved'))} · откликов {len(applied)}"]
        for code, label in applications.STAGES.items():
            lines.append(f"{label} · {sum(feed.marks[r.id]['stage'] == code for r in applied)}")
        return "\n".join(lines), [[button("Мои отклики", "applied")], HOME]
    if single is not None:
        if single not in feed.by_id:
            return "Запись не найдена.", [HOME]
        return card(feed, feed.by_id[single], "card", 0, 1, note)
    if view not in VIEWS:
        return "Выбери раздел.", MENU
    rows = feed.select(view)
    if not rows:
        return note + VIEWS[view] + " · пока пусто.", [[button("Состояние", "status")], HOME]
    index = min(index, len(rows)-1)
    return card(feed, rows[index], view, index, len(rows), note)


def card(feed, r, view, index, total, note):
    flags = feed.marks.get(r.id, {})
    heading = "Впервые в базе за 72 ч" if view == "new" else VIEWS.get(view, "Вакансия")
    date = "Создано" if r.date_kind == "created" else "Опубликовано"
    categories = {"shortlist": "подходит", "review": "проверить", "reserve": "резерв",
                  "excluded": "вне подборки"}
    states = {"active": "в источнике", "closed": "закрыта", "unknown": "статус неизвестен"}
    text = [note + f"{heading} · {index+1}/{total} · #{r.id}", clean(r.title),
            clean(r.company) + " · " + clean(r.location),
            f"{r.score}/100 · {categories[r.view]} · {states[r.source_status]} · {r.provider}",
            f"{date} {str(r.published_at or 'неизвестно')[:10]} · в базе с {feed.first[r.id][:10]}",
            "Оплата " + (clean(r.pay["evidence"]) if r.pay["status"] != "unknown" else "не определена"),
            "Совпадает · " + clean(", ".join(r.matched_skills) or "нет данных"),
            "Изучаешь · " + clean(", ".join(r.learning_skills) or "—"),
            "Вне профиля · " + clean(", ".join(r.undocumented_skills) or "—")]
    if r.education["kind"] != "not_stated":
        text.append("Проверить для 42 · " + clean(r.education["evidence"]))
    text.extend(clean(l["evidence"]) for l in r.languages)
    if r.view != "shortlist" or any("90 days" in x for x in r.reasons):
        text.extend(clean(x) for x in r.reasons[:7])
    job = feed.sources[r.id]
    result = analysis.cached(feed.db, job)
    if result is not None:
        text.append(summary(result, feed.profile))
    if flags.get("applied"):
        text.append("Этап · " + applications.STAGES.get(flags["stage"], "Откликнулась"))
        if flags.get("applied_at"):
            text.append("Дата отклика " + flags["applied_at"][:10])
    keyboard = []
    if urlsplit(r.url).scheme == "https" and len(r.url) <= 1500 and not any(c.isspace() for c in r.url):
        keyboard.append([{"text": "Открыть вакансию ↗", "url": r.url}])

    if result is not None:
        keyboard.append([button("Сравнение с профилем", f"explain:{r.id}")])
    elif feed.live_ai and analysis.Policy.from_env().allows(job):
        label = "Разобрать локально" if analysis.Policy.from_env().local else "Разобрать с ИИ · 1 запрос"
        keyboard.append([button(label, f"analyze:{r.id}")])

    if getattr(feed, "live_cv", False):
        keyboard.append([button("✨ Адаптировать CV", f"cvai:{r.id}")])
        keyboard.append([button("Порядок пунктов", f"cv:{r.id}"), button("📤 Скачать CV", "cvpdf")])

    def action(label, key):
        rev = f":{flags.get('revision', 0)}" if key in ("apply", "undo") else ""
        return button(label, f"{key}:{r.id}:{view}:{index}{rev}")

    keyboard.append([action("Убрать ⭐", "unsave") if flags.get("saved") else action("⭐ Сохранить", "save"),
                     button("Этапы и история", f"stage:{r.id}") if flags.get("applied") else action("✅ Откликнулась", "apply")])
    keyboard.append([action("Вернуть", "restore") if flags.get("hidden") else action("Скрыть", "hide")])
    keyboard.append(([button("←", f"{view}:{index-1}")] if index else []) + HOME +
                    ([button("→", f"{view}:{index+1}")] if index+1 < total else []))
    return "\n".join(text), keyboard


class ApiError(Exception):
    def __init__(self, code, delay=0):
        self.code, self.delay = code, delay


def call(client, method, **payload):
    try:
        if method == "downloadCV":
            info = call(client, "getFile", file_id=payload["file_id"])
            path = info["file_path"]
            if not re.fullmatch(r"documents/[A-Za-z0-9_-]+[.][A-Za-z0-9]+", path):
                raise ApiError(400)
            url = client.base_url.copy_with(path="/file" + client.base_url.path + path)
            data = bytearray()
            with client.stream("GET", url) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > cv_flow.MAX_FILE:
                        raise ApiError(400)
                    data.extend(chunk)
            return bytes(data)
        if method == "sendDocument":
            files = {"document": (payload.pop("filename"), payload.pop("content"), "application/pdf")}
            res = client.post(method, data=payload, files=files)
        else:
            res = client.post(method, json=payload)
        body = res.json()
        if not body.get("ok"):
            raise ApiError(body.get("error_code", res.status_code),
                           body.get("parameters", {}).get("retry_after", 0))
        return body["result"]
    except (httpx.HTTPError, ValueError, KeyError, AttributeError):
        raise ApiError(0) from None


def handle(feed, update, code, api, demo=False):
    cb = update.get("callback_query", {})
    msg = cb.get("message") or update.get("message", {})
    chat = msg.get("chat", {})
    user = (cb or msg).get("from", {}).get("id")
    if not user or chat.get("type") != "private" or chat.get("id") != user:
        return
    owner = feed.get("owner")
    if not owner:
        if not code or cb or not secrets.compare_digest(msg.get("text", "").encode(), ("/start " + code).encode()):
            return
        feed.put("owner", user)
    elif owner != str(user):
        return
    document = msg.get("document") if not cb else None
    if cb:
        try:
            api("answerCallbackQuery", callback_query_id=cb["id"])
        except ApiError:
            pass
        command = cb.get("data", "")
    else:
        raw = "/cv" if document else msg.get("text", "")
        if not raw.startswith("/"):
            return
        command = raw.split()[0][1:].split("@")[0]
        if not command.isascii() or not command.isalpha():
            return
    if command in ("cv", "cvpdf") or command.startswith(("cvuse:", "cvdrop:", "cvai:", "cvfine:", "cvpick:", "cvout:")):
        if demo or not getattr(feed, "live_cv", False):
            return api("sendMessage", chat_id=user, text="CV доступно в личном боте.")
        try:
            return cv_flow.run(feed, command, document, api, user)
        except ApiError:
            return api("sendMessage", chat_id=user, text="Ошибка передачи CV в Telegram. Проверь чат перед повтором.")
        except Exception as exc:
            print("CV operation failed", type(exc).__name__, flush=True)
            return api("sendMessage", chat_id=user, text="Не удалось обработать CV. Проверь формат, наличие текстового слоя и зависимости PDF. Для старого DOC попробуй DOCX.")
    text, keys = screen(feed, command)
    payload = dict(chat_id=user, text=("DEMO\n" if demo else "") + text,
                   reply_markup={"inline_keyboard": keys}, link_preview_options={"is_disabled": True})
    # Preserve the digest so the other cards stay reachable.
    digest = str(msg.get("text", "")).startswith("StageHunter · Впервые замечены")
    if cb and not digest and not command.startswith("card:"):
        try:
            api("editMessageText", message_id=msg["message_id"], **payload)
            return
        except ApiError as exc:
            if exc.code != 400:
                raise
    api("sendMessage", **payload)


def verify_identity(db, bot_id):
    # Older databases recorded only the polling cursor for each bot.
    saved = db.execute("SELECT value FROM bot_preferences WHERE key='bot_id'").fetchone()
    if saved:
        matches = saved[0] == str(bot_id)
    else:
        keys = {row[0] for row in db.execute("SELECT key FROM bot_preferences WHERE key GLOB 'offset:*'")}
        matches = not keys or keys == {f"offset:{bot_id}"}
    if not matches:
        raise ValueError("База связана с другим Telegram-ботом. Проверь токен и путь к базе.")


def run(path, settings, preview, demo, daily=False, digest_preview=False):
    if not path.is_file() and not daily:
        raise ValueError("Сначала выполни python -m app demo или python -m app collect")
    profile = load_profile()
    with collection_lock(path.with_suffix(".bot")), connection(path) as db:
        feed = Feed(db, settings, profile)
        if digest_preview:
            from app.daily import init, candidates, message
            init(feed)
            print("Локальный предпросмотр без сбора и отправки")
            print(message(candidates(feed), feed=feed)["text"])
            for day, state in db.execute("SELECT day,state FROM digest_days ORDER BY day DESC LIMIT 3"):
                print(day, state)
            return 0
        if preview:
            for cmd in ("start", "jobs", "ai", "full", "stats"):
                text, keys = screen(feed, cmd)
                print(text, [[b["text"] for b in line] for line in keys], sep="\n")
            return 0
        feed.live_ai = not demo
        feed.live_cv = not demo
        if not demo and not os.path.isfile("config/candidate.local.json"):
            print("Используется пример профиля. Свои навыки можно указать в config/candidate.local.json.", flush=True)
        if feed.live_ai and analysis.Policy.from_env().local:
            print("Локальный ИИ · Ollama · Qwen3 0.6B. Платные API отключены.", flush=True)
        elif feed.live_ai and analysis.Policy.from_env().enabled():
            policy = analysis.Policy.from_env()
            available = {f"{board.provider}/{board.scope}" for board in settings.boards if board.enabled}
            if not (available & policy.boards):
                raise ValueError("Нет разрешённых источников ИИ среди включённых. Проверь python -m app boards.")
            print(f"ИИ · до {policy.daily} запросов в сутки и {policy.monthly} в месяц (UTC).", flush=True)
        token = os.environ.get("STAGEHUNTER_BOT_TOKEN") or getpass.getpass("Telegram token (скрытый ввод): ")
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise ValueError("Проверь формат токена")
        with ThreadPoolExecutor(max_workers=1) as pool, httpx.Client(base_url=f"https://api.telegram.org/bot{token}/", timeout=40,
                          trust_env=False, follow_redirects=False) as client:
            def api(method, **kwargs):
                return call(client, method, **kwargs)
            try:
                me = api("getMe")
                if api("getWebhookInfo").get("url"):
                    raise ValueError("У бота активен webhook. Используй отдельного бота.")
                if not demo:
                    verify_identity(db, me["id"])
                key = "offset:" + str(me["id"])
                code = secrets.token_hex(8) if not feed.get("owner") else ""
                if code and os.getenv("STAGEHUNTER_REQUIRE_OWNER") == "1":
                    raise ValueError("Сначала привяжи владельца через bash run.sh start в личном терминале.")
                if not demo and not code and not feed.get("bot_id"):
                    feed.put("bot_id", me["id"])
                print("@" + me["username"], "Отправь в личном чате /start " + code if code else "Владелец привязан", flush=True)
                feed.daily_enabled = daily
                morning = None
                if daily:
                    from app.daily import Morning
                    morning = Morning(feed, pool, path)
                    print("Утренняя подборка включена · 08:00 Europe/Paris", flush=True)
                delay = 1
                while True:
                    if morning:
                        morning.tick(api)
                    try:
                        updates = api("getUpdates", offset=int(feed.get(key, "0")), timeout=25,
                                      allowed_updates=["message", "callback_query"])
                        for update in updates:
                            try:
                                handle(feed, update, code, api, demo)
                            except ApiError as exc:
                                if exc.code not in (400, 403):
                                    raise
                                print("Telegram rejected response", exc.code, flush=True)
                            feed.put(key, update["update_id"] + 1)
                        delay = 1
                    except ApiError as exc:
                        if exc.code in (401, 404, 409):
                            raise
                        print("Telegram retry", exc.code, flush=True)
                        time.sleep(max(delay, exc.delay))
                        delay = min(delay * 2, 60)
            except KeyboardInterrupt:
                return 0
            except ApiError as exc:
                raise ValueError(f"Telegram error {exc.code}. Check connection, token and other bot processes.") from None
