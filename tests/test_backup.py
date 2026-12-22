from pathlib import Path
import tempfile
import sqlite3
import unittest
from app.backup import snapshot
from app.repositories.database import connection


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = root/"live.db"
        self.copy = root/"backup.db"

    def test_roundtrip(self):
        with connection(self.source) as db:
            with db:
                db.execute("INSERT INTO jobs VALUES (1,'now')")
                db.execute("CREATE TABLE bot_marks(job_id,applied)")
                db.execute("INSERT INTO bot_marks VALUES(1,1)")
            snapshot(self.source, self.copy)
        self.assertEqual(self.copy.stat().st_mode & 0o777, 0o600)
        with connection(snapshot(self.copy, self.copy.with_name("new.db"))) as restored:
            self.assertEqual(restored.execute("SELECT applied FROM bot_marks").fetchone()[0], 1)
            self.assertEqual(restored.execute("SELECT count(*) FROM jobs").fetchone()[0], 1)

    def test_missing(self):
        with self.assertRaises(ValueError):
            snapshot(self.source, self.copy)
        self.assertFalse(self.source.exists())

    def test_no_overwrite(self):
        with connection(self.source):
            self.copy.write_bytes(b"keep")
            with self.assertRaises(ValueError):
                snapshot(self.source, self.copy)
            self.assertEqual(self.copy.read_bytes(), b"keep")

    def test_foreign_db(self):
        sqlite3.connect(self.source).close()
        with self.assertRaises(ValueError):
            snapshot(self.source, self.copy)
        self.assertFalse(self.copy.exists())
