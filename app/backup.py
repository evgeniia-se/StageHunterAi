"""Consistent snapshots of the local StageHunter database, including WAL changes."""
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.repositories.database import SCHEMA_VERSION


def snapshot(source: Path, destination: Path | None = None) -> Path:
    if not source.is_file():
        raise ValueError("Database not found")
    if destination is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination = Path("backups") / f"stagehunter-{stamp}.db"
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if destination.exists() or any(Path(str(destination)+s).exists() for s in ("-wal", "-shm", "-journal")):
        raise ValueError("Target or SQLite sidecar already exists. Choose a new path.")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        target = Path(tmp) / "snapshot.db"
        with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(target)) as dst:
                src.backup(dst)
                dst.execute("PRAGMA journal_mode=DELETE")
                if dst.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                    raise ValueError("Unsupported database version")
                dst.execute("SELECT id,first_seen_at FROM jobs LIMIT 1")
                dst.execute("SELECT job_id,provider FROM job_sources LIMIT 1")
                if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or dst.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Snapshot integrity check failed")
        target.chmod(0o600)
        os.link(target, destination)
    return destination
