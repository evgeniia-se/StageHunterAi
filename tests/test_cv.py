from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from app.telegram import screen, handle


class CVTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "master.md"
        self.original = b"# Contact private@example.org\r\n- Git\r\n- SQL\r\n\r\n- Linux\r\n- Python"
        self.source.write_bytes(self.original)
        self.enterContext(patch("app.cv.SOURCE", self.source))
        self.feed = Mock(live_cv=True, sources={1: dict(title="Stage", description="Python SQL")})
        self.feed.get.return_value = "11"

    def choose(self):
        text, keys = screen(self.feed, "cv:1")
        self.assertNotIn("private@", text)
        self.assertIn("SQL", text)
        self.assertEqual(len(keys), 3)
        _, keys = screen(self.feed, keys[1][0]["callback_data"])
        return keys[-2][0]["callback_data"]

    def test_selective_export_and_repeat(self):
        cmd = self.choose()
        for _ in range(2):
            self.assertIn("сохранена", screen(self.feed, cmd)[0])
        target, = (self.source.parent / "versions").glob("*.md")
        self.assertEqual(target.read_bytes(), self.original.replace(b"- Linux\r\n- Python", b"- Python\r\n- Linux"))
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.source.read_bytes(), self.original)
        target.write_text("manual edit")
        self.assertIn("Проверь", screen(self.feed, cmd)[0])
        self.assertEqual(target.read_text(), "manual edit")

    def test_changed_source(self):
        cmd = self.choose()
        self.source.write_bytes(self.original + b" SQL")
        self.assertIn("устарела", screen(self.feed, cmd)[0])
        self.assertFalse((self.source.parent / "versions").exists())

    def test_changed_job(self):
        cmd = self.choose()
        self.feed.sources[1]["description"] = "Git"
        self.assertIn("устарела", screen(self.feed, cmd)[0])

    def test_foreign_button_and_demo(self):
        cmd = self.choose()
        api = Mock()
        handle(self.feed, {"callback_query": {"from": {"id": 20}, "data": cmd,
               "message": {"chat": {"id": 20, "type": "private"}}}}, "", api)
        api.assert_not_called()
        self.feed.live_cv = False
        self.assertIn("личном", screen(self.feed, cmd)[0])
        self.assertFalse((self.source.parent / "versions").exists())

    def test_invalid_missing_and_nested(self):
        self.source.write_bytes(b"\xff")
        self.assertIn("UTF-8", screen(self.feed, "cv:1")[0])
        self.source.write_text("- Git\n- Python\n  - Linux")
        self.assertIn("Не нашёл", screen(self.feed, "cv:1")[0])
        self.source.unlink()
        self.assertIn("master.md", screen(self.feed, "cv:1")[0])
