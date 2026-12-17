# StageHunter AI

**Local-first internship discovery, AI matching and application tracking for Paris and Île-de-France.**

> **Status: v0.0.1 — collection prototype (M0 + initial M1).**  
> Working offline demonstration and SQLite pipeline; live source verification pending on the user's machine. AI matching, Telegram and application tracking are not implemented yet.

StageHunter AI is a personal project designed to reduce the time spent searching for internships after completing the Common Core at École 42 Paris. It will prioritize relevant opportunities, make educational uncertainty explicit, and support thoughtful rather than mass applications.

Target roles: Software Engineering, Backend, Full Stack, Data Analysis, BI, AI Automation, QA, Business Analysis and IT Consulting. Social-impact organizations are a priority for the future source registry and matching engine.

## What works now

- Configurable, read-only Greenhouse and Lever adapters; Adzuna adapter disabled by default (requires credentials and a terms/coverage review).
- Common validated data model, HTML text cleanup, timestamps and original source URLs.
- Versioned SQLite schema, persistent records, idempotent upserts and conservative ATS URL deduplication.
- Collection-run and source-observation logs, bounded HTTP retries and pagination, protection against overlapping collection processes.
- Basic keyword screening for internships, target roles and Paris/Île-de-France locations.
- Freshness based on successful employer observations; partial/failed searches never cause false closures.
- Offline demo using synthetic data, CLI for searching stored records, and automated tests.

## Quick start

Requirements: Linux (Ubuntu recommended), Python 3.12+, pip. macOS should also support the file lock; native Windows is not currently supported (use WSL or a Linux VM).

From the repository root:

```bash
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

No API key, paid service, Telegram account or live network access is needed **after dependencies are installed** to run the demo:

```bash
python -m app demo
python -m app demo
python -m app list --demo
python -m app list --demo --review
python -m app runs --demo
python -m unittest discover -s tests -v
```

The example has five fictional jobs (two matches, two review candidates and one excluded CDI). The second execution refreshes the same five source records without creating duplicates. Fictional employers and non-resolving URLs are deliberately used; `data/demo.db` is separate from the live database.

## Collect real jobs

The example configuration contains employer board identifiers for Dataiku, Artefact, Mirakl Labs, Theodo and DiliTrust, derived from public career pages. These are starting points, not a comprehensive search of Paris. Before live use, confirm current source terms/limits and the employer board identifiers (see [source evaluation](docs/source-evaluation.md)). Personal, non-redistributed use only; no applications are submitted.

```bash
cp config/search.example.toml config/search.local.toml
# Edit search.local.toml to change companies, keywords and city names.
python -m app init-db
python -m app collect --source greenhouse
python -m app collect --source lever
python -m app list
python -m app list --review
python -m app runs
```

Run `python -m app collect` to collect all enabled sources. Each source produces an independent run summary with counts, completeness and error category. The command exits nonzero if any run is partial or failed; no failure is silently represented as “no vacancies.”

Use `python -m app show 1` (replace 1 with an ID from the list) to inspect a stored job. Use `python -m app list --all` for all stored jobs including excluded and closed ones.

Live results are stored only locally in `data/stagehunter.db`. The real database, local config, secrets and personal CV must not be committed.

### Optional: Adzuna

After obtaining and reviewing evaluation access at [developer.adzuna.com](https://developer.adzuna.com/), enable `[adzuna]` in `config/search.local.toml`, set a small pagination cap, and export credentials locally:

```bash
read -r -p "Adzuna App ID: " ADZUNA_APP_ID
read -r -s -p "Adzuna App Key: " ADZUNA_APP_KEY
echo
export ADZUNA_APP_ID ADZUNA_APP_KEY
python -m app collect --source adzuna
```

The application does not automatically load `.env`; the example file is documentation only. Adzuna returns partial descriptions and search results, so its listings remain freshness `unknown` rather than pretending that a result proves a vacancy is open. Do not retain, redistribute or send provider content to another service except as allowed by your access terms.

## Current architecture

```mermaid
flowchart TD
    G[Greenhouse boards] --> C[Collectors]
    L[Lever boards] --> C
    A[Optional Adzuna search] --> C
    C --> V[Validate and normalize]
    V --> D[SQLite repository]
    D --> S[Deterministic screening]
    S --> CLI[Local CLI]
    D --> R[Run and observation history]
    S -.-> AI[Future AI matching]
    AI -.-> T[Future Telegram and tracking]
```

One modular Python application, one local relational database, no separate server required. Collectors know providers; processing code knows domain rules; the repository owns SQL; the service coordinates the pipeline. No network request is performed inside a write transaction.

### Database

| Table | Responsibility |
| --- | --- |
| `jobs` | Stable canonical job IDs |
| `job_sources` | Provider identities, original URLs, normalized fields and freshness |
| `job_links` | Recognized ATS URL aliases for conservative cross-source merging |
| `collection_runs` | Status, start/end timestamps, counters, completeness and sanitized errors |
| `source_observations` | Seen/missing observations in individual runs |

Each source identity is unique by provider, scope and external ID. Source records are updated in place; cross-source merging requires a recognizable, identical ATS detail URL. Similar titles alone are insufficient. Fuzzy deduplication is deferred. If a changed URL conflicts with another stable identity, the run reports a conflict rather than silently merging the jobs.

**Freshness:** a direct employer listing is active when observed; two successful complete observations of its absence classify it as closed (first absence is unknown). Reappearing jobs are reopened. Partial runs, failed requests and aggregator search omissions do not increment the absence counter. The reported state is historical evidence as of the displayed last-check time, not a guaranteed live application status.

**Screening:** the initial rules use the job title, source contract field and location words/postcodes. Unclear contract and geography go to review. These rules can miss unconventional titles and unlisted suburbs; they do not establish commute time, degree equivalence or internship agreement eligibility.

## Repository layout

```text
app/
  collectors/      # Greenhouse, Lever, Adzuna and HTTP transport
  processing/      # Text/URL normalization and screening
  repositories/    # SQLite schema and persistence
  services/        # Collection orchestration
  config.py        # Typed TOML configuration
  models.py        # Provider-independent model
  demo.py          # Synthetic HTTP responses
  main.py          # CLI
config/
  search.example.toml
  candidate.example.json
tests/             # Offline unittest tests with HTTP mocks
docs/
  START_HERE_RU.md
  source-evaluation.md
  architecture-roadmap.md
.github/workflows/ci.yml
pyproject.toml
```

## Roadmap

The [full architecture and product roadmap](docs/architecture-roadmap.md) is preserved as the original design document. It describes planned future features, not the current implementation.

- [x] M0: Python project, configurable sources, private-data conventions, synthetic demo and CI workflow definition
- [x] M1 (initial): adapters, normalization, SQLite, unique identities, basic freshness, title/location screening, unit/integration tests
- [ ] M0 validation: make live read-only requests on the user's machine; verify coverage, terms, credentials and at least one real relevant internship across the chosen sources
- [ ] M1 completion: improve role/geographic coverage, fuzzy deduplication review, stale-source handling and employer coverage
- [ ] M2: structured LLM extraction with evidence, candidate profile, education eligibility, deterministic scoring, budget limits
- [ ] M3: Telegram bot, notifications, application history and basic statistics
- [ ] M4: scheduling, resilient operation, backup/restore and v0.1 MVP release
- [ ] Post-MVP: authorized alerts, social-impact employer registry, analytics, truthful CV tailoring and optional n8n

## Testing and verification

```bash
python -m unittest discover -s tests -v
```

The tests run without credentials or network access using synthetic HTTP responses and temporary SQLite databases. They cover pagination, HTTP failure and retry behavior, malformed data, idempotence, conservative deduplication, closure and reopening, and basic filters. The GitHub Actions workflow runs tests on push and pull request. Scheduled production collection is intentionally deferred: GitHub-hosted CI runners are ephemeral and do not provide persistent SQLite storage or a continuously running Telegram bot.

**Validation status:** 35 offline tests passed and the demo was executed twice in Python 3.12. Direct external API smoke tests could not run in the preparation sandbox due to its restricted network/proxy. No real API responses or live internship collection results are claimed.

## Data and privacy

No real candidate profile or CV is included. The example candidate profile is a fictional example, for future matching tests. Use the private config and local database only. Do not publish job listings, API responses, credentials or application history. Source code license selection remains open.
