from contextlib import chdir, redirect_stdout
from shutil import copyfile
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.config import load_settings
from app.doctor import check
from app.repositories.database import connection
from app.telegram import ApiError, verify_identity


class DoctorTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.settings = load_settings(Path("config/search.example.toml"))
        self.settings.database_path = Path(tmp.name) / "db"
        with connection(self.settings.database_path) as db:
            db.execute("CREATE TABLE bot_preferences(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT INTO bot_preferences VALUES ('owner','42'),('offset:123','5')")
            db.commit()
        profile = Path(tmp.name) / "config/candidate.local.json"
        profile.parent.mkdir()
        copyfile("config/matching.example.json", profile)
        self.enterContext(chdir(tmp.name))
        self.enterContext(patch.dict(os.environ, STAGEHUNTER_BOT_TOKEN="123:fake_secret"))
        self.log = self.enterContext(redirect_stdout(StringIO()))
        self.api = self.enterContext(patch("app.doctor.call"))

    def tearDown(self):
        self.assertNotIn("fake_secret", self.log.getvalue())

    def test_legacy_and_pinned_identity(self):
        with connection(self.settings.database_path) as db:
            verify_identity(db, 123)
            with self.assertRaises(ValueError):
                verify_identity(db, 456)
            db.execute("DELETE FROM bot_preferences")
            verify_identity(db, 456)
            db.execute("INSERT INTO bot_preferences VALUES ('bot_id','456')")
            with self.assertRaises(ValueError):
                verify_identity(db, 123)

    def test_offline_never_contacts_telegram(self):
        with patch.dict(os.environ, STAGEHUNTER_BOT_TOKEN=""):
            self.assertEqual(check(self.settings), 2)
        self.api.assert_not_called()

    def test_online_only_checks_identity_and_webhook(self):
        self.api.side_effect = [{"id": 123}, {"url": ""}]
        self.assertEqual(check(self.settings, True), 0)
        self.assertEqual([c.args[1] for c in self.api.call_args_list], ["getMe", "getWebhookInfo"])

    def test_no_contact_with_wrong_bot(self):
        with patch.dict(os.environ, STAGEHUNTER_BOT_TOKEN="456:wrong"):
            with self.assertRaises(ValueError):
                check(self.settings, True)
        self.api.assert_not_called()

    def test_network_failure(self):
        self.api.side_effect = ApiError(0)
        self.assertEqual(check(self.settings, True), 2)
        self.assertIn("FAIL Ответ Telegram", self.log.getvalue())

    def test_active_webhook_blocks_polling(self):
        self.api.side_effect = [{"id": 123}, {"url": "https://example.org"}]
        self.assertEqual(check(self.settings, True), 2)

    def test_example_profile_cannot_pass_production_check(self):
        Path("config/candidate.local.json").rename("config/matching.example.json")
        self.assertEqual(check(self.settings), 2)
        self.assertIn("FAIL Личный профиль", self.log.getvalue())
