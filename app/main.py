"""Small command-line interface for the collection milestone."""
import argparse
import logging
import json
from pathlib import Path
import re
import sqlite3
import sys

import httpx
from pydantic import ValidationError

from app import __version__
from app.collectors.base import JsonClient
from app.collectors.factory import sources
from app.config import load_settings
from app.demo import demo_sources, mock_response
from app.processing.filters import education_hint, screen
from app.matching.profile import load_profile
from app.matching.ranking import rank_jobs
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


def print_ranked(repo, settings, args):
    profile = load_profile(args.profile)
    rows = rank_jobs(repo.list_jobs(), settings.search, profile,
                     impact_for=lambda job: impact_label(job, settings))
    counts = {view: sum(r.view == view for r in rows)
              for view in ("shortlist", "review", "reserve", "excluded")}
    if args.internships_only and args.id is None:
        rows = [r for r in rows if r.internship_signal and r.view != "excluded"]
    if args.id is not None:
        rows = [r for r in rows if r.id == args.id]
        if not rows:
            print("Job not found.", file=sys.stderr)
            return 2
    elif args.view != "all":
        rows = [r for r in rows if r.view == args.view]
    if args.pay and args.id is None:
        if args.pay == "unknown":
            rows = [r for r in rows if r.pay["status"] in ("unknown", "basis_unknown", "range_crosses_target")]
        else:
            rows = [r for r in rows if r.pay["status"] == args.pay]
    total = len(rows)
    rows = rows[:args.limit]
    if args.json:
        print(json.dumps({"demo": args.demo, "counts": counts, "view_total": total,
                          "results": [r.to_dict() for r in rows]}, ensure_ascii=False))
        return 0
    print(("SYNTHETIC DEMO | " if args.demo else "") +
          "Fit score (not hiring probability) | " + " | ".join(f"{k}={v}" for k, v in counts.items()))
    for r in rows:
        print(f"[{r.id}] {clean(r.title)} — {clean(r.company)} | {r.score}/100 | {r.view}")
        print(f"    {clean(r.location or 'Unknown location')} | {r.source_status} | {clean(r.role or 'unclassified')}")
        print(f"    Pay: {r.pay['status']} — {clean(r.pay['evidence'])}")
        print(f"    {r.date_kind.capitalize()}: {clean(r.published_at or 'unknown')} | Last seen: {clean(r.last_seen_at or 'unknown')}")
        print(f"    Skills mentioned & documented: {clean(', '.join(r.matched_skills) or 'none detected')}")
        print(f"    Learning: {clean(', '.join(r.learning_skills) or 'none detected')}")
        print(f"    Not documented (not necessarily required): {clean(', '.join(r.undocumented_skills) or 'none detected')}")
        print(f"    Education: {clean(r.education['evidence'])}")
        for note in r.languages:
            print(f"    Language: {clean(note['evidence'])}")
        if r.impact:
            print(f"    Mission-area preference: {clean(r.impact)}")
        print(f"    Reasons: {clean('; '.join(r.reasons))}")
        if args.id is not None:
            print(f"    Score components: {clean(r.components)}")
        print(f"    {clean(r.url)}")
    print(f"Displayed {len(rows)} of {total}; all records retained.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="StageHunter AI — internship discovery and matching")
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
    analyze = sub.add_parser("analyze", help="Compare one listing with the profile using the selected provider")
    analyze.add_argument("--id", type=int, required=True)
    export = sub.add_parser("export", help="Export private application history as CSV under exports/")
    export.add_argument("--demo", action="store_true")
    doctor = sub.add_parser("doctor", help="Check an existing personal deployment without sending messages")
    doctor.add_argument("--online", action="store_true", help="Check Telegram identity and webhook without polling")
    sub.add_parser("backup", help="Save a verified private SQLite snapshot under backups/")
    restore = sub.add_parser("restore", help="Restore snapshot to a NEW database only")
    restore.add_argument("snapshot", type=Path)
    restore.add_argument("--to", type=Path)
    bot = sub.add_parser("bot", help="Personal Telegram bot (local polling)")
    bot.add_argument("--preview", action="store_true", help="Offline menu and sample cards")
    bot.add_argument("--daily", action="store_true", help="Collect and send a summary at 08:00 Europe/Paris")
    bot.add_argument("--digest-preview", action="store_true", help="Offline preview from saved jobs")
    bot.add_argument("--demo", action="store_true")
    rank = sub.add_parser("rank", help="Explainable local candidate matching")
    rank.add_argument("--profile", type=Path, help="Defaults to candidate.local.json or matching.example.json")
    rank.add_argument("--view", choices=["shortlist", "review", "reserve", "excluded", "all"], default="shortlist")
    rank.add_argument("--internships-only", action="store_true", help="Only non-excluded rows with internship wording in title or contract")
    rank.add_argument("--pay", choices=["unknown", "at_target", "below_target"], help="Filter compensation separately")
    rank.add_argument("--id", type=int, help="Explain one job regardless of view")
    rank.add_argument("--limit", type=int, default=20)
    rank.add_argument("--json", action="store_true", help="Machine-readable output")
    rank.add_argument("--demo", action="store_true")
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
        if args.command == "doctor":
            from app.doctor import check
            return check(settings, args.online)
        if args.command in ("backup", "restore"):
            from app.backup import snapshot
            result = snapshot(path) if args.command == "backup" else snapshot(args.snapshot, args.to or path)
            print("Verified SQLite copy:", result)
            return 0
        if args.command == "analyze":
            from app.services import analysis
            from app.matching.requirements import details
            if not path.is_file():
                raise ValueError("Collect jobs first")
            profile = load_profile()
            with connection(path) as db:
                job = next((j for j in Jobs(db).list_jobs() if j["id"] == args.id), None)
                if job is None:
                    raise ValueError("Job not found")
                analysis.initialize(db)
                outcome = analysis.analyze(db, job)
                result = analysis.cached(db, job)
                if result is None:
                    if analysis.Policy.from_env().local:
                        print(analysis.LOCAL_MESSAGES.get(outcome, "Нужна активная вакансия работодателя с описанием."),
                              file=sys.stderr)
                        return 2
                    print({"disabled": "Check OPENAI_API_KEY, STAGEHUNTER_AI_BOARDS and active job text.",
                           "limited": "Request already made today or budget cap reached.",
                           "failed": "API or evidence validation failed. Try rank --id instead."}[outcome],
                          file=sys.stderr)
                    return 2
                print(f"#{job['id']} · {outcome} · {clean(job['title'])}")
                print(details(result, profile))
            return 0
        if args.command == "export":
            from app.applications import export_history
            from app.feed import Feed
            if not path.is_file():
                raise ValueError("Create a database first")
            with connection(path) as db:
                Feed(db, settings, load_profile())
                print("Private application history:", export_history(db))
            return 0
        if args.command == "bot":
            from app.telegram import run
            if args.daily and (args.demo or args.preview or args.digest_preview):
                parser.error("--daily requires a live bot")
            return run(path, settings, args.preview, is_demo, args.daily, args.digest_preview)
        if args.command in ("collect", "demo"):
            transport = httpx.MockTransport(mock_response) if is_demo else None
            with collection_lock(path), connection(path) as conn, httpx.Client(
                transport=transport, timeout=httpx.Timeout(15, connect=5),
                headers={"Accept": "application/json", "User-Agent": f"StageHunterAI/{__version__} (personal job search)"},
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
            elif args.command == "rank":
                if args.limit < 1:
                    parser.error("--limit must be positive")
                return print_ranked(repo, settings, args)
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
