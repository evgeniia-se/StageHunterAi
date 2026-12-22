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

from app.feed import Feed, ACTIONS, TOPICS, VIEWS
from app.matching.profile import load_profile
from app.repositories.database import connection, collection_lock


def button(label, data):
    return {"text": label, "callback_data": data}


def pairs(items):
    return [items[i:i+2] for i in range(0, len(items), 2)]


HOME = [button("🏠 Меню", "start")]
MENU = pairs([button(label, key) for key, label in VIEWS.items()] +
             [button("Статистика", "stats"), button("Настройки", "settings")])


def clean(text):
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", text)[:220]


def screen(feed, command):
    parts = command.split(":")
    view = parts[0]
    if view == "start":
        return "StageHunter · Париж и Île-de-France\nВыбери направление или открой подборку.", MENU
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
    if view in ACTIONS and len(parts) == 4 and parts[2] in VIEWS:
        if not parts[1].isdigit() or len(parts[1]) > 18 or not parts[3].isdigit():
            return "Открой меню заново.", [HOME]
        if not feed.mark(int(parts[1]), view):
            return "Запись не найдена.", [HOME]
        note = {"apply": "Отклик отмечен вручную. Заявка не отправлялась.",
                "save": "Сохранено.", "hide": "Скрыто."}.get(view, "Обновлено.") + "\n"
        view, index = parts[2], int(parts[3])
    elif len(parts) == 2 and parts[1].isdigit():
        index = int(parts[1])
    feed.snapshot()
    if view == "stats":
        return (f"В базе {len(feed.rows)} · в подборке {len(feed.select('jobs'))}\n"
                f"Впервые найдены за 72 ч {len(feed.select('new'))}\n"
                f"Сохранено {len(feed.select('saved'))} · откликов {len(feed.select('applied'))}", [HOME])
    if view not in VIEWS:
        return "Выбери раздел.", MENU
    rows = feed.select(view)
    if not rows:
        return note + VIEWS[view] + " · пока пусто.", [HOME]
    index = min(index, len(rows)-1)
    r = rows[index]
    flags = feed.marks.get(r.id, {})
    heading = "Впервые в базе за 72 ч" if view == "new" else VIEWS[view]
    date = "Создано" if r.date_kind == "created" else "Опубликовано"
    text = [note + f"{heading} · {index+1}/{len(rows)} · #{r.id}", clean(r.title),
            clean(r.company) + " · " + clean(r.location),
            f"{r.score}/100 · {r.view} · {r.source_status} · {r.provider}",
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
    if flags.get("applied_at"):
        text.append("Отклик отмечен " + flags["applied_at"][:10])
    keyboard = []
    if urlsplit(r.url).scheme == "https" and len(r.url) <= 1500 and not any(c.isspace() for c in r.url):
        keyboard.append([{"text": "Открыть вакансию ↗", "url": r.url}])

    def action(label, key):
        return button(label, f"{key}:{r.id}:{view}:{index}")

    keyboard.append([action("Убрать ⭐", "unsave") if flags.get("saved") else action("⭐ Сохранить", "save"),
                     action("Снять отметку", "undo") if flags.get("applied") else action("✅ Откликнулась", "apply")])
    keyboard.append([action("Вернуть", "restore") if flags.get("hidden") else action("Скрыть", "hide")])
    keyboard.append(([button("←", f"{view}:{index-1}")] if index else []) + HOME +
                    ([button("→", f"{view}:{index+1}")] if index+1 < len(rows) else []))
    return "\n".join(text), keyboard


class ApiError(Exception):
    def __init__(self, code, delay=0):
        self.code, self.delay = code, delay


def call(client, method, **payload):
    try:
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
    if cb:
        try:
            api("answerCallbackQuery", callback_query_id=cb["id"])
        except ApiError:
            pass
        command = cb.get("data", "")
    else:
        raw = msg.get("text", "")
        if not raw.startswith("/"):
            return
        command = raw.split()[0][1:].split("@")[0]
        if not command.isascii() or not command.isalpha():
            return
    text, keys = screen(feed, command)
    payload = dict(chat_id=user, text=("DEMO\n" if demo else "") + text,
                   reply_markup={"inline_keyboard": keys}, link_preview_options={"is_disabled": True})
    if cb:
        try:
            api("editMessageText", message_id=msg["message_id"], **payload)
            return
        except ApiError as exc:
            if exc.code != 400:
                raise
    api("sendMessage", **payload)


def run(path, settings, preview, demo, daily=False, digest_preview=False):
    if not path.is_file():
        raise ValueError("Сначала выполни python -m app demo или python -m app collect")
    profile = load_profile()
    with collection_lock(path.with_suffix(".bot")), connection(path) as db:
        feed = Feed(db, settings, profile)
        if digest_preview:
            from app.daily import init, candidates, message
            init(feed)
            print("Локальный предпросмотр без сбора и отправки")
            print(message(candidates(feed))["text"])
            for day, state in db.execute("SELECT day,state FROM digest_days ORDER BY day DESC LIMIT 3"):
                print(day, state)
            return 0
        if preview:
            for cmd in ("start", "jobs", "ai", "full", "stats"):
                text, keys = screen(feed, cmd)
                print(text, [[b["text"] for b in line] for line in keys], sep="\n")
            return 0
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
                key = "offset:" + str(me["id"])
                code = secrets.token_hex(8) if not feed.get("owner") else ""
                print("@" + me["username"], "Отправь в личном чате /start " + code, flush=True)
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
