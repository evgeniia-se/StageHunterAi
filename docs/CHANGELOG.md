# Changelog

## 0.0.9

- Local Qwen3 requirement classification through Ollama with no API key or cloud fallback.
- Telegram /analysis, grouped evidence, and separate local cache with a low-memory guard.
- Ubuntu launcher for a single listing or daily bot with local analysis.

## 0.0.8

- First-run daily startup, direct digest cards, source diagnostics and private application history with CSV export.
- Existing marks and application dates migrate when the feed opens. Back up before upgrading.
- Optional per-board requirement extraction, verified excerpts, local comparison, caching and shared request caps.
- Ubuntu launcher and updated [Russian guide](START_HERE_RU.md).

## v0.0.2 — 2026-12-18

### Added
- Ashby public board adapter and eight additional employer boards in an optional supplemental registry.
- Multiple configurable Adzuna searches with per-run logical page limits and overlapping-query ID deduplication.
- `boards`, `collect --board SLUG`, `list --impact`, `duplicates` commands.
- Curated mission-area tags, explicit education wording reminders and a nonprofit source research watchlist.
- 24 new automated regression tests (59 total).

### Changed
- More precise bilingual title/contract/location screening; ambiguous titles go to review.
- Recognizable Ashby job links supported as exact dedup keys; existing Adzuna IDs can be grouped across query scopes.
- Demo exercises three providers, seven fictional visible records, and one hidden posting.
- Job lists show total matching rows, source attribution, and prioritization by configured impact preference.
- SQLite schema remains version 1. Existing jobs, sources, IDs and historical observations are retained. User-specific config and runtime data are never included in the release patch.

### Verification
- Previous live Greenhouse and Lever evidence: 274 records, 18 initial keyword-screened matches, successful repeated Greenhouse collection.
- v0.0.2 passes 59 offline tests, including malformed Ashby responses, hidden listings, legacy configuration, exact and potential duplicate matching, and safe freshness.
- New live sources, authentic Adzuna credential access and real-world filter precision still require verification.

## v0.0.1
- Initial local collection pipeline, Greenhouse and Lever integration, optional single-query Adzuna, SQLite, CLI, synthetic demo, and 35 offline tests.

## 0.0.3

- Local candidate profile and deterministic, explainable scoring across eight dimensions.
- Separate shortlist, review, reserve and excluded categories without deleting records.
- Bilingual skill mentions, education and language signals, conservative monthly pay extraction.
- Freshness distinguishes employer observation and publication date.
- CLI rank with id lookup, pay filtering and JSON; 28 new matching tests, 87 total.
- Existing SQLite schema and collection commands unchanged; no network calls from matching.
