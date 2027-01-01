import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock

import httpx
from app.config import load_settings
from app.feed import Feed
from app.main import main
from app.repositories.database import connection
from app.matching.profile import load_profile
from app.telegram import handle, screen, call, ApiError


class BotTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"demo.db"
        with patch("app.main.DEMO_DB", self.path), redirect_stdout(StringIO()):
            self.assertEqual(main(["demo"]), 0)
        self.db = self.enterContext(connection(self.path))
        self.settings = load_settings(Path("config/search.example.toml"))
        self.feed = Feed(self.db, self.settings, load_profile(Path("config/matching.example.json")))
        self.api = Mock()

    def send(self, command, uid=11, kind="private"):
        msg = {"chat": {"type": kind, "id": uid}, "from": {"id": uid}, "text": command}
        handle(self.feed, {"message": msg}, "secret", self.api)

    def test_owner(self):
        self.send("/start")
        self.send("/start secret", kind="group")
        self.api.assert_not_called()
        self.send("/start secret")
        self.send("/saved", uid=20)
        self.assertEqual(self.api.call_count, 1)
        self.assertEqual(self.feed.get("owner"), "11")

    def test_foreign_button(self):
        self.feed.put("owner", 11)
        handle(self.feed, {"callback_query": {"from": {"id": 20}, "data": "apply:1:jobs:0",
                "message": {"chat": {"id": 20, "type": "private"}}}}, "", self.api)
        self.api.assert_not_called()
        self.assertFalse(self.db.execute("SELECT * FROM bot_marks").fetchall())

    def test_marks(self):
        for action in ["save", "save", "apply", "apply"]:
            screen(self.feed, action + ":1:jobs:0")
        for view in ["saved", "applied"]:
            self.assertEqual([x.id for x in self.feed.select(view)], [1])
        self.assertNotIn(1, [r.id for r in self.feed.select("jobs")])
        screen(self.feed, "undo:1:applied:0")
        self.assertFalse(self.feed.select("applied"))
        self.assertTrue(self.feed.select("saved"))

    def test_hide(self):
        screen(self.feed, "hide:1:jobs:0")
        self.assertEqual(len(self.feed.select("hidden")), 1)
        screen(self.feed, "restore:1:hidden:0")
        self.assertFalse(self.feed.select("hidden"))

    def test_settings(self):
        screen(self.feed, "off:data")
        screen(self.feed, "jobs")
        self.assertFalse(any(x.id == 1 for x in self.feed.select("jobs")))
        self.assertTrue(self.feed.select("data"))

    def test_topics(self):
        self.db.execute("UPDATE job_sources SET title='Stage Full-stack AI Integration Developer' WHERE job_id=1")
        self.feed.snapshot()
        for key in ["ai", "dev", "full", "new"]:
            self.assertIn(1, [x.id for x in self.feed.select(key)])

    def test_dates(self):
        self.db.execute("UPDATE jobs SET first_seen_at='2020-01-01T10:00:00+00:00'")
        self.feed.snapshot()
        self.assertFalse(self.feed.select("new"))

    def test_api(self):
        def respond(req):
            self.assertEqual(req.url.path, "/bot123:abc/getMe")
            return httpx.Response(200, json={"ok": True, "result": {"id": 1}})
        with httpx.Client(base_url="https://example.invalid/bot123:abc/",
                          transport=httpx.MockTransport(respond)) as client:
            self.assertEqual(call(client, "getMe")["id"], 1)

    def test_rate_limit(self):
        res = httpx.Response(429, json={"ok": False, "error_code": 429, "parameters": {"retry_after": 15}})
        with self.assertRaises(ApiError) as ctx:
            call(Mock(post=Mock(return_value=res)), "getUpdates")
        self.assertEqual(ctx.exception.delay, 15)

    def test_callback(self):
        self.feed.put("owner", 11)
        handle(self.feed, {"callback_query": {"id": "q", "from": {"id": 11},
               "data": "save:1:jobs:0", "message": {"message_id": 7,
               "chat": {"id": 11, "type": "private"}}}}, "", self.api)
        self.assertEqual([x.args[0] for x in self.api.call_args_list], ["answerCallbackQuery", "editMessageText"])
        self.assertTrue(self.feed.select("saved"))

    def test_cv_from_card_to_local_file(self):
        self.feed.put("owner", 11)
        self.feed.live_cv = True
        source = self.path.parent / "master.md"
        source.write_text("- Git\n- SQL\n")
        with patch("app.cv.SOURCE", source):
            _, keys = screen(self.feed, "card:1")
            for label in ("Порядок пунктов", "Выбрать", "Сохранить выбранное"):
                cmd = next(b["callback_data"] for row in keys for b in row if b["text"].startswith(label))
                handle(self.feed, {"callback_query": {"id": "q", "from": {"id": 11},
                       "data": cmd, "message": {"message_id": 7,
                       "chat": {"id": 11, "type": "private"}}}}, "", self.api)
                keys = self.api.call_args.kwargs["reply_markup"]["inline_keyboard"]
            output, = (source.parent / "versions").glob("*.md")
            self.assertEqual(output.read_text(), "- SQL\n- Git\n")
