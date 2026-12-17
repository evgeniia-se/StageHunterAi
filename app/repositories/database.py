"""Open SQLite with integrity checks and prevent overlapping collection runs."""
from contextlib import contextmanager
import fcntl
from pathlib import Path
import sqlite3

SCHEMA_VERSION = 1


@contextmanager
def connection(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA journal_mode=WAL")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
            conn.executescript(schema)
        elif version != SCHEMA_VERSION:
            raise RuntimeError(f"Unsupported database schema version: {version}")
        yield conn
    finally:
        conn.close()


@contextmanager
def collection_lock(path: Path):
    """Linux/macOS advisory lock; released by OS even after a process crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.resolve().with_suffix(path.suffix + ".lock")
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another collection is already running for this database") from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
