"""Non-delivering preflight for an existing single-owner installation."""
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

import httpx

from app.backup import snapshot
from app.matching.profile import load_profile
from app.telegram import ApiError, call, verify_identity


def check(settings, online=False):
    failures = []

    def report(ok, label):
        print("OK" if ok else "FAIL", label)
        if not ok:
            failures.append(label)

    report(any(b.enabled for b in settings.boards), "Включены источники работодателей")
    load_profile()
    report(Path("config/candidate.local.json").is_file(), "Личный профиль config/candidate.local.json")
    token = os.environ.get("STAGEHUNTER_BOT_TOKEN", "")
    valid = bool(re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token))
    report(valid, "Формат STAGEHUNTER_BOT_TOKEN")
    path = settings.database_path
    report(path.is_file() and os.access(path, os.W_OK) and os.access(path.parent, os.W_OK),
           "Рабочая база и каталог доступны для записи")
    if not path.is_file():
        return 2
    with TemporaryDirectory() as tmp:
        copy = snapshot(path, Path(tmp) / "check.db")
        print("OK Снимок SQLite, схема, целостность и внешние ключи")
        with closing(sqlite3.connect(copy)) as db:
            prefs = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_preferences'").fetchone()
            owner = prefs and db.execute("SELECT value FROM bot_preferences WHERE key='owner'").fetchone()
            report(owner and owner[0].isdigit(), "Владелец Telegram привязан")
            if valid and prefs:
                verify_identity(db, token.split(":")[0])
            if online and valid:
                try:
                    with httpx.Client(base_url=f"https://api.telegram.org/bot{token}/",
                                      timeout=10, trust_env=False) as client:
                        me = call(client, "getMe")
                        report(str(me["id"]) == token.split(":")[0], "Telegram подтвердил бота")
                        report(not call(client, "getWebhookInfo")["url"], "Webhook отключён")
                except (ApiError, KeyError, TypeError):
                    report(False, "Ответ Telegram API, проверь сеть и токен")
    if not online:
        print("Сеть не проверялась. Для проверки Telegram добавь --online.")
    return 2 if failures else 0
