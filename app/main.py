"""Small command-line interface for the collection milestone."""
import argparse
import logging
from pathlib import Path
import re
import sqlite3
import sys

import httpx
from pydantic import ValidationError

from app.collectors.base import JsonClient
from app.collectors.factory import sources
from app.config import load_settings
from app.demo import demo_sources, mock_response
from app.processing.filters import education_hint, screen
from app.processing.duplicates import duplicate_candidates
from app.processing.impact import impact_label
from app.repositories.database import collection_lock, connection
from app.repositories.jobs import Jobs
from app.services.pipeline import collect_sources

DEMO_DB = Path("data/demo.db")


def clean(value) -> str:
    # Provider text is untrusted; remove terminal control / bidirectional characters.
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", str(value))


def report_run(run: dict) -> None:
    print(
        f"{clean(run['provider'])}/{clean(run['scope'])}: {run['status']} | "
        f"found={run['found']} new={run['new_jobs']} refreshed={run['refreshed']} "
        f"merged={run['merged']} conflicts={run['conflicts']} skipped={run['skipped']} "
        f"complete={bool(run['complete'])}",
        flush=True,
    )
    if run["error"]:
        print(f"  {clean(run['error'])}", flush=True)


def _decision(job: dict, settings):
    return screen(job["title"], job["contract_hint"], job["location"], settings.search, job["description"])


def print_jobs(repo: Jobs, settings, *, review: bool, all_jobs: bool, limit: int, impact_only: bool = False):
    jobs = repo.list_jobs()
    visible = []
    for job in jobs:
        decision = _decision(job, settings)
        label = impact_label(job, settings)
        if impact_only and not label:
            continue
        if not all_jobs and (job["status"] == "closed" or decision.status != ("review" if review else "match")):
            continue
        visible.append((job, decision, label))
    # Prefer the user-requested mission areas; preserve chronological order within each group.
    if not all_jobs:
        visible.sort(key=lambda row: not bool(row[2]))
    for job, decision, label in visible[:limit]:
        print(f"[{job['id']}] {clean(job['title'])} — {clean(job['company'])}")
        print(f"    {clean(job['location'] or 'Location unknown')} | {job['status']} | {decision.status}: {decision.reason}")
        if label:
            print(f"    Mission-area preference: {clean(label)}")
        note = education_hint(job["title"], job["description"])
        if note:
            print(f"    Education note: {note}")
        print(f"    Last checked: {job['last_checked_at']} | sources: {job['source_count']} | provider: {job['provider']}")
        print(f"    {clean(job['url'])}")
    print(f"Displayed {min(limit, len(visible))} of {len(visible)} job(s) in this view; {len(jobs)} unique records in this database.")
    if not visible:
        print("No matching rows in this view. Check 'runs', try 'list --review' or 'list --all'.")


def print_duplicates(repo: Jobs, settings, *, limit: int, include_all: bool):
    jobs = repo.list_jobs()
    if not include_all:
        jobs = [job for job in jobs if _decision(job, settings).status != "exclude"]
    pairs = duplicate_candidates(jobs)
    for pair in pairs[:limit]:
        print(f"[{pair.left['id']}] ↔ [{pair.right['id']}] — {clean(pair.left['company'])}")
        print(f"    {clean(pair.left['title'])} | {clean(pair.left['url'])}")
        print(f"    {clean(pair.right['title'])} | {clean(pair.right['url'])}")
        details = f"title overlap={pair.title_similarity:.0%}"
        if pair.description_similarity is not None:
            details += f" | description overlap={pair.description_similarity:.0%}"
        print(f"    {details} | {pair.reason}")
    print(f"Displayed {min(limit, len(pairs))} of {len(pairs)} potential duplicate pairs; no data was merged or deleted.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="StageHunter AI — internship collection prototype")
    parser.add_argument("--config", type=Path, help="Defaults to config/search.local.toml, then example config")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="Initialize the local database")
    collect = sub.add_parser("collect", help="Fetch configured live sources (real HTTP requests)")
    collect.add_argument("--source", choices=["greenhouse", "lever", "ashby", "adzuna"])
    collect.add_argument("--board", help="Only the specified employer board slug")
    sub.add_parser("boards", help="List configured sources and employer boards")
    sub.add_parser("demo", help="Run three synthetic sources without internet; uses data/demo.db")
    listing = sub.add_parser("list", help="List target internships from the database")
    mode = listing.add_mutually_exclusive_group()
    mode.add_argument("--review", action="store_true", help="Show ambiguous contracts, roles or locations")
    mode.add_argument("--all", action="store_true", help="Show all rows including excluded and closed")
    listing.add_argument("--limit", type=int, default=30)
    listing.add_argument("--impact", action="store_true", help="Only configured mission areas")
    listing.add_argument("--demo", action="store_true", help="Read isolated demo database")
    dup = sub.add_parser("duplicates", help="Review similar listings without modifying the database")
    dup.add_argument("--demo", action="store_true")
    dup.add_argument("--limit", type=int, default=30)
    dup.add_argument("--all", action="store_true", help="Include jobs excluded by role/contract filter (not closed jobs)")
    detail = sub.add_parser("show", help="Show a job description by numeric ID")
    detail.add_argument("id", type=int)
    detail.add_argument("--demo", action="store_true")
    runs = sub.add_parser("runs", help="Show collection history and errors")
    runs.add_argument("--demo", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    # HTTP client logs can contain credentials in a query URL; never enable them here.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    cfg = args.config or Path("config/search.local.toml")
    if args.config is None and not cfg.exists():
        cfg = Path("config/search.example.toml")
    try:
        settings = load_settings(cfg)
        if args.command == "boards":
            for board in settings.boards:
                print(f"{board.provider}/{clean(board.scope)} | {clean(board.company)} | {'enabled' if board.enabled else 'disabled'}"
                      + (f" | mission: {clean(board.impact)}" if board.impact else ""))
            print(f"Adzuna: {'enabled' if settings.adzuna.enabled else 'disabled (opt-in)'}")
            return 0
        is_demo = args.command == "demo" or getattr(args, "demo", False)
        path = DEMO_DB if is_demo else settings.database_path
        if not is_demo and path.resolve() == DEMO_DB.resolve():
            raise ValueError("The live database cannot use the reserved demo path")
        if args.command in ("collect", "demo"):
            transport = httpx.MockTransport(mock_response) if is_demo else None
            with collection_lock(path), connection(path) as conn, httpx.Client(
                transport=transport, timeout=httpx.Timeout(15, connect=5),
                headers={"Accept": "application/json", "User-Agent": "StageHunterAI/0.0.2 (personal job search)"},
                follow_redirects=False,
            ) as client:
                adapters = demo_sources(client) if is_demo else sources(settings, JsonClient(client), args.source, args.board)
                if not adapters:
                    print("No selected sources enabled. Check the configuration.", file=sys.stderr)
                    return 2
                print(f"{'SYNTHETIC DEMO' if is_demo else 'LIVE COLLECTION'} — {path}", flush=True)
                repo = Jobs(conn)
                failed = False
                for run in collect_sources(repo, adapters):
                    report_run(run)
                    failed |= run["status"] != "success"
                print_jobs(repo, settings, review=False, all_jobs=False, limit=30)
                return int(failed)
        with connection(path) as conn:
            repo = Jobs(conn)
            if args.command == "init-db":
                print(f"Database ready: {path}")
            elif args.command == "list":
                if args.limit < 1:
                    parser.error("--limit must be positive")
                print_jobs(repo, settings, review=args.review, all_jobs=args.all, limit=args.limit, impact_only=args.impact)
            elif args.command == "duplicates":
                if args.limit < 1:
                    parser.error("--limit must be positive")
                print_duplicates(repo, settings, limit=args.limit, include_all=args.all)
            elif args.command == "runs":
                for run in repo.list_runs():
                    print(f"Run {run['id']} | {run['started_at']}", flush=True)
                    report_run(run)
            elif args.command == "show":
                job = next((r for r in repo.list_jobs() if r["id"] == args.id), None)
                if not job:
                    print("Job not found.", file=sys.stderr)
                    return 2
                print(f"{clean(job['title'])} — {clean(job['company'])}\n{clean(job['location'])}\n{clean(job['url'])}")
                print(f"Status: {job['status']} | provider: {job['provider']} | last checked: {job['last_checked_at']}")
                label = impact_label(job, settings)
                if label:
                    print(f"Mission-area preference: {clean(label)}")
                note = education_hint(job["title"], job["description"])
                if note:
                    print(f"Education note: {note}")
                print("Description:" if job["description_complete"] else "Description (partial or unavailable):")
                print(clean(job["description"]))
        return 0
    except ValidationError:
        print("Invalid configuration: check field names, board slugs and search terms.", file=sys.stderr)
    except ImportError:
        print("HTTP transport dependency unavailable. For a SOCKS proxy, install the httpx[socks] extra in your virtual environment.", file=sys.stderr)
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
        # Application errors never contain provider request URLs; do not dump tracebacks.
        print(f"StageHunter could not complete the command: {clean(exc)}", file=sys.stderr)
    return 2
