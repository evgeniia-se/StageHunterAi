"""Private Telegram feed. Keep state separate from job collection tables."""
import json
import time
from datetime import datetime, timezone
from itertools import zip_longest

from app import applications
from app.services import analysis
from app.matching.ranking import rank_jobs, age_days, internship_signal
from app.processing.impact import impact_label
from app.processing.filters import contains, local_location
from app.repositories.jobs import Jobs

TOPICS = {"data": "📊 Data / BI", "ai": "🤖 AI Integration", "dev": "💻 Разработка",
          "full": "🧩 Full-stack", "impact": "💚 Социальные проекты", "other": "Другие"}
VIEWS = {"jobs": "Подборка", "new": "Новые за 72 ч", **TOPICS, "saved": "⭐ Сохранённые",
         "applied": "📋 Мои отклики", "hidden": "Скрытые", "older": "Старые 90+ дней"}
ACTIONS = {"save": ("saved", 1), "unsave": ("saved", 0), "apply": ("applied", 1),
           "undo": ("applied", 0), "hide": ("hidden", 1), "restore": ("hidden", 0)}


def topics(row):
    result = set()
    if row.role in ("data_analysis", "data_engineering", "business_analysis"):
        result.add("data")
    if row.role == "ai_automation":
        result.add("ai")
    if row.role in ("software", "qa") or contains(row.title, ["developer", "développeur", "développeuse", "software engineer"]):
        result.add("dev")
    if contains(row.title, ["full stack", "fullstack"]):
        result.update(("full", "dev"))
    if not result:
        result.add("other")
    if row.impact:
        result.add("impact")
    return result


class Feed:
    def __init__(self, db, settings, profile):
        self.db, self.settings, self.profile = db, settings, profile
        db.executescript("""
        CREATE TABLE IF NOT EXISTS bot_preferences(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS bot_marks(
          job_id INTEGER PRIMARY KEY REFERENCES jobs(id), saved INTEGER DEFAULT 0,
          applied INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0, applied_at TEXT);
        """)
        applications.initialize(db)
        analysis.initialize(db)
        self.live_ai = False

    def get(self, key, default=""):
        row = self.db.execute("SELECT value FROM bot_preferences WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO bot_preferences VALUES (?,?)", (key, str(value)))

    def enabled(self):
        return set(json.loads(self.get("topics", json.dumps(list(TOPICS)))))

    def mark(self, job_id, action, *, expected=None):
        field, value = ACTIONS[action]
        if field == "applied":
            return applications.change(self.db, job_id, "applied" if value else "undo", expected=expected)
        with self.db:
            if not self.db.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
                return False
            self.db.execute("INSERT OR IGNORE INTO bot_marks(job_id) VALUES (?)", (job_id,))
            self.db.execute(f"UPDATE bot_marks SET {field}=? WHERE job_id=?", (value, job_id))
        return True

    def snapshot(self, *, include=None):
        now = datetime.now(timezone.utc)
        self.marks = applications.marks(self.db)
        version = self.db.execute("PRAGMA data_version").fetchone()[0]
        tracked = set(self.marks)
        if include is not None:
            tracked.add(include)
        if (version != getattr(self, "_version", None) or time.monotonic() >= self._expires
                or not tracked.issubset(self.by_id)):
            # Feed.select always requires an internship signal outside tracked jobs.
            # Skip costly description analysis for unrelated permanent positions.
            jobs = [job for job in Jobs(self.db).list_jobs()
                    if job["id"] in tracked or internship_signal(job)]
            self.sources = {job["id"]: job for job in jobs}
            self.rows = rank_jobs(jobs, self.settings.search, self.profile,
                                  now=now, impact_for=lambda j: impact_label(j, self.settings))
            self._version = version
            self._expires = time.monotonic() + 60
        self.by_id = {r.id: r for r in self.rows}
        self.first = dict(self.db.execute("SELECT id, first_seen_at FROM jobs"))
        self.now = now

    def select(self, view):
        if view in ("saved", "applied", "hidden"):
            rows = [r for r in self.rows if self.marks.get(r.id, {}).get(view)]
            if view == "applied":
                rows.sort(key=lambda r: (self.marks[r.id]["changed_at"] or "", self.marks[r.id]["revision"]), reverse=True)
            return rows
        enabled = self.enabled()
        groups = {}
        for r in self.rows:
            flags = self.marks.get(r.id, {})
            if flags.get("hidden") or flags.get("applied") or not r.internship_signal:
                continue
            if r.view == "excluded" or not local_location(r.location, self.settings.search):
                continue
            tags = topics(r)
            if not (view in tags if view in TOPICS else tags & enabled):
                continue
            age = age_days(r.published_at, self.now)
            old = age is not None and age > 90
            if view == "older" and not old:
                continue
            if view == "new":
                seen = age_days(self.first.get(r.id), self.now)
                if old or seen is None or seen > 3:
                    continue
            # Keep older roles accessible, but rotate employers within each priority tier.
            tier = (old, {"shortlist": 0, "review": 1, "reserve": 2}[r.view])
            groups.setdefault(tier, {}).setdefault(r.company.casefold(), []).append(r)
        return [r for tier in sorted(groups) for batch in zip_longest(*groups[tier].values())
                for r in batch if r is not None]
