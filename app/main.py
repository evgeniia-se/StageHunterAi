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
from app.processing.filters import screen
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


def print_jobs(repo: Jobs, search, *, review: bool, all_jobs: bool, limit: int):
    jobs = repo.list_jobs()
    count = 0
    for job in jobs:
        decision = screen(job["title"], job["contract_hint"], job["location"], search)
        if not all_jobs and (job["status"] == "closed" or decision.status != ("review" if review else "match")):
            continue
        if count >= limit:
            break
        print(f"[{job['id']}] {clean(job['title'])} — {clean(job['company'])}")
        print(f"    {clean(job['location'] or 'Location unknown')} | {job['status']} | {decision.status}: {decision.reason}")
        print(f"    Last checked: {job['last_checked_at']} | sources: {job['source_count']}")
        print(f"    {clean(job['url'])}")
        count += 1
    print(f"Displayed {count} job(s); {len(jobs)} unique records in this database.")
    if not count:
        print("No matching rows in this view. Check 'runs', try 'list --review' or 'list --all'.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="StageHunter AI — internship collection prototype")
    parser.add_argument("--config", type=Path, help="Defaults to config/search.local.toml, then example config")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="Initialize the local database")
    collect = sub.add_parser("collect", help="Fetch configured live sources (real HTTP requests)")
    collect.add_argument("--source", choices=["greenhouse", "lever", "adzuna"])
    sub.add_parser("demo", help="Run both synthetic sources without internet; uses data/demo.db")
    listing = sub.add_parser("list", help="List target internships from the database")
    mode = listing.add_mutually_exclusive_group()
    mode.add_argument("--review", action="store_true", help="Show ambiguous contracts or locations")
    mode.add_argument("--all", action="store_true", help="Show all rows including excluded and closed")
    listing.add_argument("--limit", type=int, default=30)
    listing.add_argument("--demo", action="store_true", help="Read isolated demo database")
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
        is_demo = args.command == "demo" or getattr(args, "demo", False)
        path = DEMO_DB if is_demo else settings.database_path
        if not is_demo and path.resolve() == DEMO_DB.resolve():
            raise ValueError("The live database cannot use the reserved demo path")
        if args.command in ("collect", "demo"):
            transport = httpx.MockTransport(mock_response) if is_demo else None
            with collection_lock(path), connection(path) as conn, httpx.Client(
                transport=transport, timeout=httpx.Timeout(15, connect=5),
                headers={"Accept": "application/json", "User-Agent": "StageHunterAI/0.0.1 (personal job search)"},
                follow_redirects=False,
            ) as client:
                adapters = demo_sources(client) if is_demo else sources(settings, JsonClient(client), args.source)
                if not adapters:
                    print("No selected sources enabled. Check the configuration.", file=sys.stderr)
                    return 2
                print(f"{'SYNTHETIC DEMO' if is_demo else 'LIVE COLLECTION'} — {path}", flush=True)
                repo = Jobs(conn)
                failed = False
                for run in collect_sources(repo, adapters):
                    report_run(run)
                    failed |= run["status"] != "success"
                print_jobs(repo, settings.search, review=False, all_jobs=False, limit=30)
                return int(failed)
        with connection(path) as conn:
            repo = Jobs(conn)
            if args.command == "init-db":
                print(f"Database ready: {path}")
            elif args.command == "list":
                if args.limit < 1:
                    parser.error("--limit must be positive")
                print_jobs(repo, settings.search, review=args.review, all_jobs=args.all, limit=args.limit)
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
