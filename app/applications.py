"""Private application log. bot_marks remains readable by earlier releases."""
import csv
from datetime import datetime, timezone
import os
from pathlib import Path
import re

from app.repositories.jobs import Jobs

STAGES = {
    "applied": "Откликнулась",
    "interview": "Собеседование",
    "offer": "Оффер",
    "rejected": "Отказ",
    "withdrawn": "Сняла заявку",
}
LABELS = {**STAGES, "undo": "Отметка снята"}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS application_events(
            id INTEGER PRIMARY KEY,
            job_id INTEGER NOT NULL REFERENCES jobs(id),
            stage TEXT NOT NULL CHECK(stage IN
                ('applied','interview','offer','rejected','withdrawn','undo')),
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS application_history ON application_events(job_id,id);
    """)
    # Preserve the original timestamp for pre-upgrade applications.
    with db:
        db.execute("""
            INSERT INTO application_events(job_id,stage,changed_at)
            SELECT m.job_id,'applied',COALESCE(m.applied_at,CURRENT_TIMESTAMP)
            FROM bot_marks m WHERE m.applied=1
            AND NOT EXISTS (SELECT 1 FROM application_events e WHERE e.job_id=m.job_id)
        """)


def history(db, job_id, limit=8):
    return db.execute("""
        SELECT id,stage,changed_at FROM application_events
        WHERE job_id=? ORDER BY id DESC LIMIT ?
    """, (job_id, limit)).fetchall()


def change(db, job_id, stage, *, expected=None):
    """Update history and the feed flag together. Ignore expired buttons."""
    if stage not in LABELS:
        return False
    with db:
        if not db.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
            return False
        db.execute("INSERT OR IGNORE INTO bot_marks(job_id) VALUES (?)", (job_id,))
        latest = history(db, job_id, 1)
        revision = latest[0]["id"] if latest else 0
        if expected is not None and revision != expected:
            return False
        current = latest[0]["stage"] if latest else "undo"
        if current == stage:
            return True
        if current == "undo" and stage != "applied":
            return False
        if current != "undo" and stage == "applied" and expected is None:
            # A replay of an old 'Apply' must not reset a later interview.
            return True
        active = int(stage != "undo")
        db.execute("""UPDATE bot_marks SET applied=?,
            applied_at=CASE WHEN ? THEN COALESCE(applied_at,CURRENT_TIMESTAMP) END
            WHERE job_id=?""", (active, active, job_id))
        db.execute("INSERT INTO application_events(job_id,stage) VALUES (?,?)", (job_id, stage))
    return True


def marks(db):
    return {row["job_id"]: dict(row) for row in db.execute("""
        SELECT m.*, e.stage, e.changed_at, COALESCE(e.id,0) AS revision
        FROM bot_marks m LEFT JOIN application_events e ON e.id=(
            SELECT MAX(id) FROM application_events WHERE job_id=m.job_id)
    """)}


def _cell(value):
    # Titles, employer names and URLs originate outside this application.
    text = re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", str(value)).strip()
    return "'" + text if text.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) else text


def export_history(db, directory=Path("exports")):
    """One row per manual event. Do not include profile data or job descriptions."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = directory / f"applications-{stamp}.csv"
    jobs = {j["id"]: j for j in Jobs(db).list_jobs()}
    with open(path, "x", encoding="utf-8-sig", newline="",
                   opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
        writer.writerow(["event_id", "job_id", "company", "title", "stage", "changed_utc", "url"])
        for event in db.execute("SELECT * FROM application_events ORDER BY id"):
            job = jobs[event["job_id"]]
            writer.writerow([event["id"], job["id"], _cell(job["company"]), _cell(job["title"]),
                             event["stage"], event["changed_at"], _cell(job["url"])])
    return path
