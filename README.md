# StageHunter AI

**Find internships around Paris, compare requirements and track applications in Telegram.**

**v0.0.7** · Python, SQLite, Greenhouse, Lever, Ashby and optional Adzuna.

StageHunter grew out of my own internship search at 42 Paris. The first strict filter returned zero matches from 891 saved records. Treating degree wording as a review signal and refining contract rules surfaced 17 candidates in the same dataset. Ranking is rule-based. LLM analysis is planned.

Run `python -m app bot --digest-preview` for a local preview or `python -m app bot --daily` for a morning summary at 08:00 Europe/Paris. See [daily setup](docs/DAILY-RU.md).

Target roles: Software Engineering, Backend, Full Stack, Data Analysis, BI, AI Automation, QA, Business Analysis and IT Consulting. Socially useful work is a configurable preference, not an automatic judgment about a company or employer.

## Deployment and snapshots

[Local Docker checks and VPS migration](docs/DEPLOY-RU.md). The default registry has 23 boards. Use `python -m app backup` before moving a database.

## What's new in v0.0.2

- **Ashby** — supports documented public job-board API v1, stable posting IDs, published timestamps, secondary locations and visibility restrictions.
- **13 configured employer boards** (previously five). Eight additions: Doctolib, Alan, Back Market, Qonto, Pennylane, 360Learning, Ekimetrics and Vestiaire Collective.
- **Adzuna multi-query search** — optional, capped pages, overlapping-search deduplication, source attribution and safe error handling. Requires the user's own credentials and review of usage limits.
- **Conservative duplicate review** — similar title/location/description candidates reported separately; no speculative auto-merging.
- **Bilingual screening** — communication titles mentioning AI go to review, apprenticeships mislabeled as internships are excluded, broad role keywords require clarification; French synonyms supported.
- **Mission-area prioritization** — curated labels plus explicit Theodo public-sector/healthcare titles. The label is a preference, not proof of a position's impact.
- **Education wording hints** — surface end-of-studies or degree wording, never infer formal equivalence or reject on education yet.
- **Compatibility** — unchanged SQLite schema version and stable IDs; original local search configuration preserved. Existing data remains usable.

See [release notes](docs/CHANGELOG.md) and [upgrade instructions (Russian)](docs/UPDATE-v0.0.2-RU.md).

## Quick start

Requirements: Linux (Ubuntu recommended), Python 3.12+, pip. macOS may also be used (advisory file lock); Windows via WSL or Linux VM.

From the repository root:

```bash
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

If updating from v0.0.1, **do not recreate the project, delete your database, or overwrite your local config**. Apply the update patch, review the changes and install the new package into the existing virtual environment.

Test without live APIs or keys after installing dependencies:

```bash
python -m app demo
python -m app demo
python -m app list --demo
python -m unittest discover -s tests -v
```

The example now has seven fictional records across three ATS adapters (three strong matches, two review candidates, two excluded). The second execution refreshes the same seven records. A hidden Ashby posting is intentionally not ingested. Demo data remains in `data/demo.db`, isolated from live data.

## Live collection

First review current source conditions and the public board references in [source evaluation](docs/source-evaluation.md). No credentials are needed for the documented read endpoints of the three ATS providers. The seed registry is not comprehensive, and a public career page does not guarantee current API accessibility or a matching internship.

```bash
# New installations only; do not overwrite an existing local config.
test -f config/search.local.toml || cp config/search.example.toml config/search.local.toml

python -m app boards
python -m app init-db
python -m app collect --source ashby --board doctolib
python -m app collect --source ashby
python -m app collect --source greenhouse
python -m app collect --source lever
python -m app list --limit 100
python -m app list --impact
python -m app list --review
python -m app duplicates
python -m app runs
```

`collect` without arguments fetches every enabled source. `--board` limits collection to a configured employer slug. Each run reports its own counters, completeness and sanitized failure, without treating errors as no jobs. When a provider fails, remaining providers can run independently.

`list` shows relevant internships (curated mission-area preferences first); `--review` shows ambiguous rows; `--all` shows all records including excluded and closed; `--limit` increases the displayed count. `show 1` opens the saved data for job ID 1. `duplicates` only reports candidate pairs; it does not merge or delete DB rows.

### Employer registry

`config/search.example.toml` contains the original five employer boards and search criteria. `config/employers.toml` contains eight supplemental, reviewed board identifiers with optional mission labels.

Existing `config/search.local.toml` still takes precedence, and by default the supplemental registry is merged into it. Add a matching board entry with `enabled = false` to disable a specific supplemental board; set top-level `include_registry = false` to disable all supplemental boards. Local matching board definitions override the registry including labels. The CLI must run from the project root.

A watchlist of true nonprofit/public-interest sources appears in [source evaluation](docs/source-evaluation.md). Automated ingestion from those sites is deferred pending a permitted interface; no scraping barriers are bypassed.

### Optional: Adzuna

Obtain your own evaluation access at [developer.adzuna.com](https://developer.adzuna.com/) and review account limits and [terms](https://developer.adzuna.com/docs/terms_of_service). Then set `enabled = true` in the `[adzuna]` section of your local TOML. Optionally adopt the example's multi-query settings; old local configurations remain accepted with the original single search.

```toml
[adzuna]
enabled = true
where = "Île-de-France"
what = "stage"
pages = 1
results_per_page = 30
extra_queries = ["stage data", "stage informatique", "stage intelligence artificielle", "internship software", "stage business analyst"]
max_pages_per_run = 6
```

Six logical page requests maximum with this configuration (transport retries can add actual HTTP attempts). The application validates configured page limits; stop on auth/quota/network failure. Choose limits for your account.

```bash
read -r -p "Adzuna App ID: " ADZUNA_APP_ID
read -r -s -p "Adzuna App Key: " ADZUNA_APP_KEY
echo
export ADZUNA_APP_ID ADZUNA_APP_KEY
python -m app collect --source adzuna
```

The commands above use Bash; if your shell is Zsh, run `bash` first, then activate the virtual environment within Bash. Alternatively set the variables in a private local shell configuration. Do not send API keys in chat, commit them or enable verbose HTTP logging. The application does not automatically load `.env`.

Adzuna provides description snippets; overlap between search queries is expected. Repeated IDs across configured search scopes retain provenance while grouping the job. Listings are marked freshness `unknown`, not confirmed open. Source records and links are retained locally and displayed with provider attribution. No public job-feed redistribution or external LLM processing of job content is performed.

## Architecture

```mermaid
flowchart TD
    G[Greenhouse boards] --> C[Source adapters]
    L[Lever boards] --> C
    H[Ashby boards] --> C
    A[Optional Adzuna search] --> C
    C --> V[Validate and normalize]
    V --> D[SQLite repository]
    D --> S[Deterministic screening]
    D --> R[Run and observation history]
    D --> P[Potential duplicate review]
    S --> CLI[Local CLI]
    P --> CLI
    S -.-> AI[Future AI matching]
    AI -.-> T[Future Telegram and tracking]
```

One modular Python application, one local relational database, no separate server required. Collectors know providers; processing code knows domain rules; the repository owns SQL; the service coordinates the pipeline. No network request is performed inside a write transaction.

### Database and freshness

| Table | Responsibility |
| --- | --- |
| `jobs` | Stable canonical job IDs |
| `job_sources` | Provider identities, original URLs, normalized fields and freshness |
| `job_links` | Recognized ATS URL aliases for conservative cross-source merging |
| `collection_runs` | Start/end timestamps, counters, completeness and sanitized errors |
| `source_observations` | Seen/missing observations in individual runs |

Each source identity is unique by provider, scope and external ID. Source records are updated in place; cross-source merging requires a recognizable identical ATS detail URL or a stable Adzuna advertisement ID within the France integration. Potential duplicates are reported using employer, title overlap, overlapping location and, when available, complete description 4-word-shingle similarity. Similar names alone do not authorize a merge. Unlisted Ashby direct-link-only postings are never ingested.

Direct employer listings are active when observed; two successful complete observations of absence classify them as closed (first absence is unknown). Reappearing jobs are reopened. Partial runs, failed requests and aggregator search omissions never increment absence counts. State reflects the last verified observation, not guaranteed live application status.

### Screening and limitations

Rules are bilingual and use title, structured contract type, location words/postcodes and limited description evidence. Roles must match configured preferences and recognizable technical/business role phrases. Broad titles, ambiguous contract/location requirements and technical responsibilities that appear only in descriptions go to review. Explicit non-internship titles override an unreliable generic provider hint. There is no route/commute calculation, scoring model or validated degree-equivalence logic yet. Mission tags indicate configured areas of interest rather than audited impact. No obvious job-search heuristic can replace the candidate's judgment.

## Repository layout

```text
app/
  collectors/      # Greenhouse, Lever, Ashby, Adzuna and HTTP transport
  processing/      # Normalization, screening, duplicate and impact review
  repositories/    # SQLite schema and persistence
  services/        # Collection orchestration
  config.py        # Typed TOML configuration
  models.py        # Provider-independent model
  demo.py          # Synthetic HTTP responses
  main.py          # CLI
config/
  employers.toml
  search.example.toml
  candidate.example.json
tests/             # Offline unittest tests with HTTP mocks
docs/
  START_HERE_RU.md
  UPDATE-v0.0.2-RU.md
  CHANGELOG.md
  source-evaluation.md
  architecture-roadmap.md
.github/workflows/ci.yml
pyproject.toml
```

## Roadmap

The [full architecture and product roadmap](docs/architecture-roadmap.md) is preserved as the original design document. It describes planned future features, not the current implementation.

- [x] M0: Python project, configurable sources, private-data conventions, synthetic demo and CI workflow definition
- [x] M0 live feasibility: Greenhouse and Lever verified on the user's machine
- [x] M1: normalization, SQLite, unique identities, basic freshness, title/location screening
- [x] M1 expansion: Ashby adapter, eight additional employer boards, optional Adzuna multi-query search, duplicate review, mission labels and initial education hints
- [ ] M1 live validation: verify new employer feeds, Adzuna credentials, coverage and false positives
- [ ] M2: structured LLM extraction with evidence, candidate profile, education eligibility, deterministic scoring, budget limits
- [ ] M3: Telegram bot, notifications, application history and basic statistics
- [ ] M4: scheduling, resilient operation, backup/restore and v0.1 MVP release
- [ ] Post-MVP: authorized alerts and nonprofit sources, analytics, truthful CV tailoring and optional n8n

## Testing and verification

```bash
python -m unittest discover -s tests -v
```

HTTP mocks and temporary local databases cover response shapes, hidden postings, pagination, retries, deduplication, reopening, malformed data, existing configuration, bounded multi-query search, new screening and duplicate review. Tests need no credentials or real network. The GitHub Actions workflow runs tests and demo smoke checks on push and pull request. Scheduled production collection is deferred: GitHub-hosted CI runners are ephemeral and do not provide persistent SQLite storage or a continuously running Telegram bot.

**Validation status:** on December 18, 2026 the developer's local v0.0.1 run collected 274 canonical records from five employer boards and returned 18 keyword-screened matches; the second Greenhouse collection refreshed 108 existing records without new IDs. In v0.0.2, 59 offline tests passed. New Ashby boards and Adzuna remain to be verified on a machine with authorized live API access. Counts in the previous version are not promises of current or future market coverage.

## Data and privacy

No real candidate profile or CV is included. The fictional profile is reserved for future matching tests. Use the private config and local database only. Do not publish job listings, API responses, credentials or application history. Source code license selection remains open.

## v0.0.3 — Local explainable matching

Use `python -m app rank` to rank saved internships against an editable candidate
profile. The existing `list` command remains the first-pass screen.
Run `python -m app rank --view review`, `--view reserve`, or `--view excluded`
to inspect other categories, `--pay unknown` to isolate uncertain compensation,
and `--id JOB_ID` for component-level explanations. `--json` provides structured
output for future integrations; `--demo` reads only the synthetic database.
Copy `config/matching.example.json` to `config/candidate.local.json` to change the
profile. No external AI processing or database migration is performed.
See [Russian upgrade instructions](docs/UPDATE-v0.0.3-RU.md) for limitations,
scoring details, and safe patch installation.

## Telegram 0.0.5

[Setup and privacy](docs/TELEGRAM-RU.md) · `python -m app bot --preview` · `python -m app bot`
