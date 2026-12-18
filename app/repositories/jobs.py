"""Persistent source identity, provenance, conservative merging and freshness."""
from collections import defaultdict
from datetime import datetime
import sqlite3

from app.models import Collection, Posting, utc_now
from app.processing.normalizer import job_identity_url


def timestamp(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class Jobs:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def start_run(self, provider: str, scope: str) -> int:
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO collection_runs(provider, scope, started_at, status) VALUES (?, ?, ?, 'running')",
                (provider, scope, utc_now()),
            )
        return cursor.lastrowid

    def finish_run(self, run_id: int, result: Collection) -> dict:
        run = self.conn.execute("SELECT * FROM collection_runs WHERE id=?", (run_id,)).fetchone()
        if run is None or run["status"] != "running":
            raise ValueError("Invalid collection run")
        if any((p.provider, p.scope) != (run["provider"], run["scope"]) for p in result.postings):
            raise ValueError("Collection contains records from another source")
        new = refreshed = merged = conflicts = 0
        now = utc_now()
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            for posting in result.postings:
                outcome, conflict = self._upsert(posting, run_id, now)
                new += outcome == "new"
                refreshed += outcome == "refreshed"
                merged += outcome == "merged"
                conflicts += conflict
            # A complete, successful employer feed is the only absence evidence.
            if result.complete and result.status == "success" and run["provider"] in ("greenhouse", "lever", "ashby"):
                missing = self.conn.execute(
                    """SELECT id, missing_count, status FROM job_sources
                    WHERE provider=? AND scope=? AND status != 'closed'
                    AND id NOT IN (SELECT job_source_id FROM source_observations WHERE run_id=?)""",
                    (run["provider"], run["scope"], run_id),
                ).fetchall()
                for row in missing:
                    count = row["missing_count"] + 1
                    status = "closed" if count >= 2 else "unknown"
                    self.conn.execute(
                        "UPDATE job_sources SET missing_count=?, status=?, last_checked_at=? WHERE id=?",
                        (count, status, now, row["id"]),
                    )
                    self.conn.execute(
                        "INSERT INTO source_observations VALUES (?, ?, ?, 'missing')",
                        (run_id, row["id"], now),
                    )
            self.conn.execute(
                """UPDATE collection_runs SET finished_at=?, status=?, complete=?, found=?, new_jobs=?,
                refreshed=?, merged=?, conflicts=?, skipped=?, error=? WHERE id=?""",
                (now, result.status, int(result.complete), len(result.postings), new, refreshed, merged,
                 conflicts, result.skipped, "; ".join(result.errors) or None, run_id),
            )
        return dict(self.conn.execute("SELECT * FROM collection_runs WHERE id=?", (run_id,)).fetchone())

    def _upsert(self, p: Posting, run_id: int, now: str) -> tuple[str, bool]:
        conn = self.conn
        existing = conn.execute(
            "SELECT id, job_id FROM job_sources WHERE provider=? AND scope=? AND external_id=?",
            (p.provider, p.scope, p.external_id),
        ).fetchone()
        key = job_identity_url(p.url)
        linked = conn.execute("SELECT job_id FROM job_links WHERE canonical_url=?", (key,)).fetchone() if key else None
        # Adzuna IDs are namespaced by FR; the same advertisement may appear in multiple searches.
        similar_source = None
        if p.provider == "adzuna":
            similar_source = conn.execute(
                "SELECT job_id FROM job_sources WHERE provider=? AND external_id=? ORDER BY id LIMIT 1",
                (p.provider, p.external_id),
            ).fetchone()
        conflict = bool(existing and linked and existing["job_id"] != linked["job_id"])
        conflict = conflict or bool(not existing and linked and similar_source and linked["job_id"] != similar_source["job_id"])
        if existing:
            job_id = existing["job_id"]
            outcome = "refreshed"
        elif similar_source:
            job_id = similar_source["job_id"]
            outcome = "merged"
        elif linked:
            job_id = linked["job_id"]
            outcome = "merged"
        else:
            job_id = conn.execute("INSERT INTO jobs(first_seen_at) VALUES (?)", (now,)).lastrowid
            outcome = "new"
        if key and not conflict:
            conn.execute("INSERT OR IGNORE INTO job_links VALUES (?, ?)", (key, job_id))
        # Never let a partial aggregator overwrite employer-level facts.
        status = "active" if p.authoritative else "unknown"
        conn.execute(
            """INSERT INTO job_sources (
            job_id, provider, scope, external_id, title, company, location, contract_hint,
            description, description_complete, url, published_at, updated_at, authoritative,
            status, missing_count, first_seen_at, last_seen_at, last_checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            ON CONFLICT(provider, scope, external_id) DO UPDATE SET
            title=excluded.title, company=excluded.company, location=excluded.location,
            contract_hint=excluded.contract_hint, description=excluded.description,
            description_complete=excluded.description_complete, url=excluded.url,
            published_at=COALESCE(excluded.published_at, job_sources.published_at),
            updated_at=COALESCE(excluded.updated_at, job_sources.updated_at),
            status=excluded.status, missing_count=0, last_seen_at=excluded.last_seen_at,
            last_checked_at=excluded.last_checked_at""",
            (job_id, p.provider, p.scope, p.external_id, p.title, p.company, p.location,
             p.contract_hint, p.description, int(p.description_complete), p.url, timestamp(p.published_at),
             timestamp(p.updated_at), int(p.authoritative), status, now, now, now),
        )
        source_id = conn.execute(
            "SELECT id FROM job_sources WHERE provider=? AND scope=? AND external_id=?",
            (p.provider, p.scope, p.external_id),
        ).fetchone()["id"]
        conn.execute("INSERT INTO source_observations VALUES (?, ?, ?, 'seen')", (run_id, source_id, now))
        return outcome, conflict

    def list_jobs(self) -> list[dict]:
        grouped: dict[int, list[dict]] = defaultdict(list)
        for row in self.conn.execute("SELECT * FROM job_sources ORDER BY last_seen_at DESC, id DESC"):
            grouped[row["job_id"]].append(dict(row))
        jobs = []
        for job_id, rows in grouped.items():
            direct = [r for r in rows if r["authoritative"]]
            evidence = direct or rows
            if any(r["status"] == "active" for r in evidence):
                status = "active"
            elif direct and all(r["status"] == "closed" for r in direct):
                status = "closed"
            else:
                status = "unknown"
            best = next((r for r in evidence if r["status"] == status), evidence[0])
            jobs.append({**best, "id": job_id, "status": status, "source_count": len(rows)})
        return jobs

    def list_runs(self, limit: int = 20) -> list[dict]:
        return [dict(row) for row in self.conn.execute(
            "SELECT * FROM collection_runs ORDER BY id DESC LIMIT ?", (limit,),
        )]
