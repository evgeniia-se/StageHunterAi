import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import httpx

from app import applications, daily
from app.feed import Feed
from app.repositories.database import connection
from app.repositories.jobs import Jobs
from app.services.pipeline import collect_sources
from app.telegram import screen, handle, run
from tests import test_bot as fixtures


def callbacks(keys):
    return [b["callback_data"] for line in keys for b in line if "callback_data" in b]


class Applications(TestCase):
    setUp = fixtures.BotTests.setUp

    def test_digest_to_interview_and_reopen(self):
        daily.init(self.feed)
        self.feed.put("owner", 11)
        daily.deliver(self.feed, "2026-12-20", ({1, 4}, 2, 3), self.api)
        payload = self.api.call_args.kwargs
        self.assertIn("/status", payload["text"])
        self.assertIn("card:1", callbacks(payload["reply_markup"]["inline_keyboard"]))
        cb = {"id": "test", "from": {"id": 11}, "data": "card:1",
              "message": {"chat": {"type": "private", "id": 11}, "message_id": 42}}
        handle(self.feed, {"callback_query": cb}, "", self.api)
        self.assertEqual(self.api.call_args.args[0], "sendMessage")
        self.assertIn("#1", self.api.call_args.kwargs["text"])
        card = self.api.call_args.kwargs["reply_markup"]["inline_keyboard"]
        apply = next(k for k in callbacks(card) if k.startswith("apply:"))
        _, keys = screen(self.feed, apply)
        self.assertIn("stage:1", callbacks(keys))
        _, choices = screen(self.feed, "stage:1")
        keys = callbacks(choices)
        interview = next(k for k in keys if k.endswith(":interview"))
        stale = next(k for k in keys if k.endswith(":rejected"))
        screen(self.feed, interview)
        for command in [interview, stale, apply]:
            screen(self.feed, command)
        with connection(self.path) as db:
            feed = Feed(db, self.settings, self.feed.profile)
            self.assertIn("Собеседование", screen(feed, "applications")[0])
            self.assertIn("Собеседование · 1", screen(feed, "stats")[0])
            self.assertEqual([x["stage"] for x in applications.history(db, 1)],
                             ["interview", "applied"])
            self.assertNotIn(1, [r.id for r in feed.select("jobs")])
            self.assertIn("доставлена", screen(feed, "status")[0])

    def test_all_stages_undo_reapply(self):
        self.feed.mark(1, "save")
        self.feed.mark(1, "apply")
        for stage in ("interview", "rejected", "offer", "withdrawn", "undo"):
            _, keys = screen(self.feed, "stage:1")
            screen(self.feed, next(k for k in callbacks(keys) if k.endswith(":" + stage)))
        self.feed.snapshot()
        self.assertFalse(self.feed.select("applied"))
        self.assertTrue(self.feed.select("saved"))
        self.assertIsNone(self.feed.marks[1]["applied_at"])
        self.feed.mark(1, "apply")
        self.assertEqual(len(applications.history(self.db, 1)), 7)

    def test_migrate_old_marks_once(self):
        with self.db:
            self.db.execute("INSERT INTO bot_marks VALUES(1,1,1,0,'2026-12-01 01:02:03')")
        for _ in range(2):
            Feed(self.db, self.settings, self.feed.profile)
        rows = applications.history(self.db, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["changed_at"], "2026-12-01 01:02:03")

    def test_private_export(self):
        self.feed.mark(1, "apply")
        with self.db:
            self.db.execute("UPDATE job_sources SET title=' =1+1' WHERE job_id=1")
        with TemporaryDirectory() as tmp:
            path = applications.export_history(self.db, Path(tmp))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with path.open(encoding="utf-8-sig") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(rows[0]["title"], "'=1+1")
            self.assertEqual(rows[0]["stage"], "applied")
            self.assertNotIn("description", rows[0])

    def test_bad_buttons_and_other_chat_are_harmless(self):
        self.feed.put("owner", 11)
        self.feed.mark(1, "apply")
        for bad in ["apply:²:jobs:0", "stage:1:0:bad", "stage:1", "stage:1:x:offer", "card:" + "9"*50]:
            screen(self.feed, bad)
        cb = {"id": "test", "from": {"id": 12}, "data": "stage:1:1:offer",
              "message": {"chat": {"type": "private", "id": 12}, "message_id": 42}}
        handle(self.feed, {"callback_query": cb}, "", self.api)
        self.api.assert_not_called()
        self.assertEqual(len(applications.history(self.db, 1)), 1)

    def test_bad_source_cannot_abort_collection_or_log_secrets(self):
        from app.models import Collection
        bad, good = Mock(provider="lever", scope="a"), Mock(provider="ashby", scope="b")
        bad.collect.side_effect = ValueError("private-api-token")
        good.collect.return_value = Collection(complete=True)
        a, b = collect_sources(Jobs(self.db), [bad, good])
        self.assertEqual((a["status"], b["status"]), ("failed", "success"))
        self.assertNotIn("private-api-token", a["error"])

    def test_all_employers_down_even_if_aggregator_works(self):
        self.settings.adzuna.enabled = True
        def respond(req):
            if req.url.host == "api.adzuna.com":
                return httpx.Response(200, json={"results": []})
            return httpx.Response(404)
        with patch.dict("os.environ", ADZUNA_APP_ID="example", ADZUNA_APP_KEY="example"):
            with self.assertRaises(RuntimeError):
                daily.refresh(self.path, self.settings, transport=httpx.MockTransport(respond))

    def test_first_daily_start_creates_db_and_waits_for_owner(self):
        new = self.path.with_name("new.db")
        with patch.dict("os.environ", STAGEHUNTER_BOT_TOKEN="123:fake"), patch("builtins.print"), \
                patch("app.telegram.call", side_effect=[{"id": 1, "username": "demo"}, {}, KeyboardInterrupt]):
            self.assertEqual(run(new, self.settings, False, False, daily=True), 0)
        with connection(new) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM collection_runs").fetchone()[0], 0)

    def test_skip_permanent_postings_but_retain_saved_and_total(self):
        text, _ = screen(self.feed, "stats")
        self.assertIn("В базе 7", text)
        self.assertNotIn(2, self.feed.by_id)
        self.feed.mark(2, "save")
        self.feed.snapshot()
        self.assertEqual(self.feed.select("saved")[0].id, 2)
        self.assertNotIn(2, [j.id for j in self.feed.select("jobs")])
