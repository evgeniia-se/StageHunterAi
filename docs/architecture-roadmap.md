# StageHunter AI

**An AI-assisted internship discovery, matching and application tracking system for Paris and Île-de-France.**

> Project status: **Design & planning — pre-MVP**  
> Intended stack: Python · SQLite · Telegram Bot API · LLM API  
> Scope: single-user, local-first, low-cost portfolio project.

## Table of contents

- [Problem and objectives](#problem-and-objectives)
- [Scope and MVP](#scope-and-mvp)
- [Architecture](#architecture)
- [Data sources](#data-sources)
- [Data pipeline](#data-pipeline)
- [AI matching and eligibility](#ai-matching-and-eligibility)
- [Data model](#data-model)
- [Telegram interface](#telegram-interface)
- [Reliability and security](#reliability-and-security)
- [Technology stack](#technology-stack)
- [Repository structure](#repository-structure)
- [Development roadmap](#development-roadmap)
- [Getting started](#getting-started)
- [Testing and evaluation](#testing-and-evaluation)
- [Cost and deployment](#cost-and-deployment)
- [Future improvements](#future-improvements)

## Problem and objectives

Finding an internship is not just a search problem. Offers are fragmented across platforms, duplicated, sometimes outdated, and often difficult to assess against a candidate's actual skills and educational background. Repeated manual searches and generic alerts create noise without improving decision-making.

StageHunter AI aims to reduce that noise by collecting opportunities, validating their freshness, evaluating their relevance and helping the candidate manage the entire application journey.

The project is motivated by a real internship search following completion of the Common Core at École 42 Paris. In particular, it addresses the ambiguity of French educational requirements such as `Bac+3`, `Bac+5`, `école d'ingénieurs` and `formation équivalente`, without assuming a formal degree equivalence or rejecting potentially relevant opportunities prematurely.

### Objectives

- Discover relevant internships from multiple authorized data sources.
- Detect duplicate and potentially closed listings while preserving source provenance.
- Compare job requirements with a structured candidate profile using AI.
- Distinguish confirmed eligibility from requirements that need clarification.
- Deliver actionable, personalized notifications through Telegram.
- Track applications, interviews, rejections and offers.
- Measure job-search performance and eventually assist with truthful CV tailoring.

### Target opportunities

| Dimension | Scope |
| --- | --- |
| Geography | Paris and Île-de-France; configurable commute preferences |
| Contract | Internship (`stage`); apprenticeships (`alternance`) are a future extension |
| Engineering | Software Engineering, Backend, Full Stack, QA |
| Data | Data Analysis, Business Intelligence |
| AI | AI Automation, AI-assisted workflows |
| Business | Business Analysis, IT Consulting |
| Preferred impact | Social innovation, public-interest technology, healthcare, education, nonprofits and other socially useful projects |
| Languages | French and English job descriptions |

Search preferences are configurable rather than hard-coded into the application.

## Scope and MVP

The MVP must provide an end-to-end workflow that is useful to one real candidate, not merely a demonstration of an LLM call.

| Capability | MVP (v0.1) | Later |
| --- | --- | --- |
| Job collection | Two independent authorized sources | More ATS providers, email alerts and curated sources |
| Data quality | Normalization, deduplication, basic freshness checks | Improved entity resolution and coverage monitoring |
| Matching | Structured AI analysis, evidence and deterministic scoring | Feedback-driven ranking and model comparison |
| Notifications | Telegram digest and job details | Personalized delivery preferences |
| Application tracking | Save, applied, interview, rejected, offer, withdrawn | Email-assisted status updates |
| Analytics | Basic counts and export | Interactive dashboard and cohort analysis |
| CV assistance | — | Draft tailored CVs and cover letters for human review |
| Deployment | Local execution and scheduled collection | Docker and always-on hosting |

**Non-goals:** automatic job applications, bulk outreach, bypassing access controls, training a custom LLM, microservices, and a multi-user SaaS platform.

## Architecture

StageHunter AI will use a **modular monolith**: one Python codebase, clear internal module boundaries, a shared SQLite database and replaceable integrations. The collector, AI provider and delivery interface should evolve independently without requiring a redesign of the core business logic.

```mermaid
flowchart TD
    S[Authorized job sources] --> C[Source adapters]
    C --> N[Normalize and validate]
    N --> D[Deduplicate and upsert]
    D --> DB[(SQLite)]
    DB --> F[Rule-based filtering]
    F --> A[AI requirement extraction and matching]
    P[Private candidate profile] --> A
    A --> V[Validate AI output]
    V --> R[Deterministic scoring and eligibility rules]
    R --> DB
    DB --> O[Notification queue]
    O --> T[Telegram bot]
    T --> U[Candidate]
    U -->|Save or update application status| T
    T --> H[Application tracking service]
    H --> DB
    DB -.-> B[Future analytics and CV assistant]
    K[Scheduler] --> C
    K --> O
```

### Module responsibilities

| Module | Responsibility |
| --- | --- |
| `collectors` | Retrieve provider data through documented interfaces; implement pagination and provider-specific rate limits. |
| `processing` | Convert provider records to a shared schema, identify duplicates and apply freshness rules. |
| `matching` | Extract requirements, assess evidence against the candidate profile, validate AI output and calculate scores. |
| `repositories` | Encapsulate SQL queries, transactions, migrations and persistence. |
| `services` | Coordinate collection, analysis, delivery and application status changes. |
| `bot` | Translate Telegram commands and button callbacks into service calls. |
| `config` | Define search scope, employer boards, scoring weights and runtime limits. |

### Design decisions

- **Python-first:** business rules stay in testable code. n8n is optional orchestration, not a second implementation of core logic.
- **SQLite-first:** suitable for a single-user application with modest write concurrency; no external database server required.
- **Adapters at the boundaries:** provider-specific fields and API clients never leak into the matching or tracking modules.
- **Persist before side effects:** jobs and their analysis are saved before notifications are delivered, allowing retries after failures.
- **Human-in-the-loop:** the candidate remains responsible for application decisions and any changes to their CV.
- **Local-first:** keep personal data on the user's machine by default and disclose what is sent to external APIs.

The scheduler and Telegram polling process can run separately from the same codebase. Database transactions must remain short; no network request should hold a database write transaction open.

## Data sources

The source strategy favors documented APIs and user-authorized alerts rather than indiscriminate scraping. Each adapter needs its own coverage, quota, retention and permitted-use review.

| Source | Integration strategy | Phase |
| --- | --- | --- |
| [Greenhouse](https://docs.greenhouse.io/job-board.html) | Public job board read API; configured employer boards | First PoC / MVP candidate |
| [Adzuna](https://developer.adzuna.com/) | Search API with application credentials; evaluate France coverage and terms | First PoC / MVP candidate |
| [Lever](https://github.com/lever/postings-api) | Public postings API; configured employer boards | Alternative MVP source / expansion |
| [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) | Published job postings API | Expansion |
| [Jobs that make sense](https://jobs.makesense.org/) | Authorized alerts or manual imports | Expansion / social impact |
| LinkedIn, Indeed, Welcome to the Jungle | User-authorized alerts or manual imports, subject to provider terms | Expansion |
| [PASS – Fonction publique](https://www.pass.fonction-publique.gouv.fr/) | Investigate permitted access and import methods | Expansion / public sector |
| [France Travail](https://www.data.gouv.fr/dataservices/api-offres-demploi) | Reassess official API availability | Deferred |
| [La Bonne Alternance](https://api.apprentissage.beta.gouv.fr/) | API discovery for apprenticeship opportunities | Deferred |

Source documentation reviewed on 2026-12-15. The France Travail job-offer API is currently not exposed on its developer portal according to the public data catalog. Adzuna provides evaluation access subject to its [API terms](https://developer.adzuna.com/docs/terms_of_service) and account limits. Public ATS endpoints are employer-specific, not global search engines. Public availability alone does not establish permission to redistribute data or send it to an external AI provider.

**Validation gate:** live credentials, coverage, employer board identifiers, attribution requirements and permitted processing must be verified before an adapter is enabled. If Adzuna is unsuitable, Greenhouse + Lever (or another approved provider) will be the initial pair. No integration is claimed to be operational yet.

A curated employer registry will support social-impact organizations. The registry records a verified career page, provider, board identifier and impact category; an organization is not assumed to have a supported API or a current vacancy.

## Data pipeline

### 1. Collect and normalize

Every source adapter returns a common record containing the provider and external identifier, title, employer, location, contract type, application URL, available description, publication timestamp and retrieval timestamp. Missing values remain `null`; an incomplete description is explicitly marked as such.

A proposed adapter contract is `fetch(query, cursor) -> FetchPage`, where `FetchPage` contains records, a next cursor and metadata describing the request's coverage. Adapters also declare whether they return a complete employer board or a partial search result.

### 2. Deduplicate and persist

1. Upsert exact source identities using a unique `(provider, source_scope, external_id)` key.
2. Compare canonical application URLs while preserving meaningful job identifiers and required attribution.
3. Compare normalized employer, job title, location, department, dates and description similarity for cross-source duplicates.
4. Merge only high-confidence matches; flag ambiguous matches for review.
5. Retain every contributing source, its original link and its last observation date.

Different roles at the same employer must not be merged merely because their titles are similar. Reposted or materially changed listings should preserve history and trigger reassessment when appropriate.

### 3. Check freshness

Use `active`, `closed` and `unknown` as listing states, with a reason and a verification timestamp. Source-level state and canonical job state are separate: an aggregator's stale listing cannot override an authoritative closure from the employer, and one source's failure cannot close every job.

| Evidence | Decision |
| --- | --- |
| Present on a successful, authoritative employer feed | Active |
| Explicit closure or confirmed removal | Closed |
| Missing from a complete, successfully retrieved employer feed | Recheck; close only under the configured confirmation policy |
| Missing from a filtered, truncated or failed search | Unknown; never infer closure solely from absence |
| HTTP 403, 429, timeout or server error | Unknown / retry; retain previous verified observation |
| HTTP 200 without clear application status | Not sufficient evidence of an open vacancy |

Record `published_at`, `updated_at` (when available), `first_seen_at`, `last_seen_at` and `last_checked_at` separately. Use UTC internally and display local times in `Europe/Paris`.

### 4. Filter, analyze and deliver

Apply cheap rules first: confirmed contract mismatch, location outside the configured scope, known closure and explicit mandatory conflicts. Missing information remains a review signal rather than an automatic rejection. Analyze only eligible candidates for matching or ambiguous cases worth reviewing; reprocess when the relevant inputs change. Create a persistent notification task after scoring.

## AI matching and eligibility

The LLM is a language-understanding component, not an autonomous decision-maker.

### Candidate profile

The real profile will be stored in a private local JSON file. It describes skills with supporting projects or experience, education, languages, availability, contract preferences and professional interests. A synthetic example will be committed to GitHub.

The profile must distinguish verified qualifications from unconfirmed information, including degree equivalence and internship agreement availability (`convention de stage`). No personal contact details are needed for matching.

### Division of responsibilities

| Deterministic Python logic | LLM-assisted analysis |
| --- | --- |
| Data validation and deduplication | Extract and interpret job requirements |
| Hard filters and scoring formulas | Distinguish mandatory and preferred qualifications |
| Explicitly verified eligibility conflicts | Compare job requirements with candidate evidence |
| Cache keys and notification decisions | Explain gaps and identify ambiguous requirements |
| Persistence and status changes | Suggest points to clarify or highlight |

### Eligibility policy

| Status | Meaning |
| --- | --- |
| `ELIGIBLE` | Available evidence supports the explicit mandatory criteria. Not a guarantee of employer acceptance. |
| `POSSIBLY_ELIGIBLE` | A plausible match with flexible or equivalent requirements. |
| `UNCERTAIN` | Important information is missing or requires confirmation from the school or employer. |
| `NOT_ELIGIBLE` | A confirmed mandatory requirement conflicts with a verified candidate fact. |

For example, `Bac+5 ou équivalent` is not automatically equivalent to École 42 Common Core. The system must not invent a degree, declare a convention de stage available without confirmation, or treat a preferred qualification as mandatory.

### Structured AI output

Illustrative response for a fictional job:

```json
{
  "role_family": "data_analysis",
  "requirements": [
    {
      "criterion": "Python",
      "importance": "mandatory",
      "match": "met",
      "job_evidence": "Python required",
      "candidate_evidence_ids": ["project_data_01"]
    },
    {
      "criterion": "Master's degree or equivalent",
      "importance": "mandatory",
      "match": "unknown",
      "job_evidence": "Master's degree or equivalent",
      "candidate_evidence_ids": []
    }
  ],
  "unknowns": ["Confirm whether the employer accepts École 42"],
  "summary": "Relevant technical profile; educational eligibility needs confirmation."
}
```

Validate output against a Pydantic schema. Evidence quotes must correspond to the available job text and candidate evidence IDs must exist in the private profile. Invalid output gets a bounded retry; persistent failure is recorded as `analysis_failed`, never as a fabricated score.

### Matching score

The final score is a configurable weighted sum computed by Python, not an uncalibrated probability generated by the model.

| Criterion | Initial weight |
| --- | ---: |
| Skills and experience | 30% |
| Educational fit | 20% |
| Role and professional interests | 20% |
| Location and commute | 10% |
| Internship conditions | 10% |
| Social impact preference | 10% |

```text
matching_score = sum(weight_i * criterion_score_i) / sum(weight_i)
```

Each criterion is rated on a 0–100 scale under documented rules. Weights and thresholds are experimental. Unknown criteria are represented separately: report a score interval by treating unknown criteria as 0 and 100 at its bounds, plus evidence coverage (the sum of weights for known criteria). Do not silently score unknown facts as false. Rank well-evidenced matches by their lower bound; route uncertain cases to a separate review section.

Initial policy: a lower-bound score of 80+ is high priority, 65–79 is worth reviewing, and below 65 is lower priority, provided evidence coverage is at least 70%. Low coverage or unresolved mandatory requirements trigger manual review. A confirmed mandatory conflict overrides any score. Social impact never compensates for ineligibility.

Cache analyses using a fingerprint of relevant job content, candidate profile, prompt version and model configuration. Scoring rules can be updated independently of LLM extraction.

## Data model

```mermaid
erDiagram
    JOBS ||--|{ JOB_SOURCES : appears_on
    JOBS ||--o{ JOB_ANALYSES : evaluated_by
    JOBS ||--o{ APPLICATIONS : receives
    APPLICATIONS ||--o{ APPLICATION_EVENTS : records
    JOBS ||--o{ NOTIFICATIONS : generates
    COLLECTION_RUNS ||--o{ SOURCE_OBSERVATIONS : logs
    JOB_SOURCES ||--o{ SOURCE_OBSERVATIONS : observed_in
```

| Table | Key fields and purpose |
| --- | --- |
| `jobs` | `id`, employer, title, location, contract, description, content hash, freshness status and timestamps |
| `job_sources` | `job_id`, provider, source scope, external ID, original URL, source state and observation timestamps |
| `job_analyses` | `job_id`, input fingerprint, eligibility, score bounds, evidence coverage, structured result, model and prompt versions |
| `applications` | `id`, `job_id`, status, application date, CV version and notes |
| `application_events` | `application_id`, previous/new status, timestamp, notes; append-only history |
| `notifications` | `job_id`, event key, destination, delivery state, attempts and next retry timestamp |
| `collection_runs` | Provider, scope, start/end timestamps, status, completeness, counters and sanitized error |
| `source_observations` | `run_id`, `job_source_id`, observation timestamp and state |

Use foreign keys, unique constraints, indexes on lookup and status fields, and versioned SQL migrations. Update application status and its event history in one transaction. Keep provider data only as permitted by the relevant terms; do not commit a live database to GitHub.

## Telegram interface

Telegram is the initial user interface; a web frontend is not required for the MVP. The [Bot API](https://core.telegram.org/bots/api) supports long polling, avoiding a public webhook endpoint for local development.

Proposed commands and inline actions:

| Command / action | Behavior |
| --- | --- |
| `/start`, `/help` | Explain available features |
| `/today` | Show newly discovered and prioritized jobs |
| `/saved` | View shortlisted jobs |
| `/applications` | Display application status and recent updates |
| `/stats` | Show basic search and application counts |
| Open / Save / Applied / Dismiss | Open original listing or update local state |
| Details / Update status | Inspect evidence and record an application event |

Example notification (fictional data):

```text
Stage — Data & Digital Analyst | Example Association
Paris | 6 months | Employer listing checked today
Match: 78–88/100 | Evidence coverage: 90%
Eligibility: UNCERTAIN

Strengths: Python, SQL, data visualization
To clarify: acceptance of École 42 as an equivalent qualification
Social impact: digital inclusion

[Open listing] [Save] [Applied] [Details] [Dismiss]
```

Send a concise daily digest (initially 08:00 Paris time) with an optional review section. The user must start the bot first. Commands and callback queries are restricted to the configured Telegram user/chat.

## Reliability and security

| Risk | Mitigation |
| --- | --- |
| API failure or rate limit | Request timeouts; bounded retries with exponential backoff and jitter; respect `Retry-After`; isolate failures by source. |
| Missing pages or interrupted collection | Record incomplete runs and pagination state; never infer closure from incomplete results. |
| Duplicate processing | Idempotent upserts, unique keys, analysis fingerprints and non-overlapping collection runs. |
| Telegram delivery failure | Persistent notification queue with retry limits and unique event keys. Delivery is at-least-once; an ambiguous network timeout can still lead to a duplicate message. |
| Invalid or hallucinated AI output | Schema and evidence validation; bounded retry; manual review; no automatic rejection based solely on model output. |
| Prompt injection in job listings | Treat descriptions as untrusted data, constrain model output, disable model tool access, never execute instructions found in listings. |
| Unexpected API expenses | Per-run and monthly analysis budgets, token limits, caching and a switch to disable AI. |
| Leaked secrets or candidate information | Local private profile, environment variables, redacted logs, synthetic fixtures, `.gitignore` and secret scanning. |
| Unauthorized bot interaction | Allowlist Telegram user and chat IDs for every command and callback; validate callback identifiers. |
| Database loss | Consistent SQLite backups and periodic restore tests; preserve private backups outside Git. |

Use parameterized SQL, validate incoming payloads and keep external requests limited to configured providers. If URL verification is added, block local/private network destinations and validate redirects to prevent SSRF. Configure SQLite foreign keys on each connection, a busy timeout and WAL on supported local storage. Keep the system usable when the AI provider is unavailable: collection, saved jobs and application tracking should continue to work.

Send only the minimum professional profile and job text necessary for LLM analysis, and only where source terms permit external processing. Do not send contact details, credentials, personal documents or application history by default. Review the chosen AI provider's data-use and retention policies before activation.

### Observability

Record structured logs with a run ID, source, duration, counters and sanitized error category. The daily report should distinguish **no new jobs found** from **collection failed or coverage incomplete**. Report queued, delivered and failed notifications, stale jobs and AI analysis failures. Never log API keys or entire CVs.

## Technology stack

| Technology | Purpose | Adoption |
| --- | --- | --- |
| Python 3.12+ | Application and domain logic | MVP |
| HTTPX | HTTP client, timeouts and API calls | MVP |
| Pydantic | Typed models and schema validation | MVP |
| SQLite / Python `sqlite3` | Local relational storage | MVP |
| python-telegram-bot | Telegram commands and polling | MVP |
| Provider SDK or HTTPX | Replaceable LLM integration | MVP |
| cron / systemd timer | Scheduled collection on Linux | MVP |
| pytest | Unit and integration testing | MVP |
| Ruff | Linting and formatting | MVP |
| GitHub Actions | Automated tests and static checks | MVP |
| Docker | Reproducible deployment | After MVP |
| Streamlit | Analytics dashboard | Later |
| n8n | Optional email and workflow orchestration | Later |

Use a `pyproject.toml` and a pinned dependency lock or requirements file. Confirm supported Python and package versions during project initialization. Start with synchronous collection and bounded requests; introduce concurrency only if measurements justify it.

## Repository structure

Proposed target structure, not a listing of existing files:

```text
StageHunter-AI/
├── app/
│   ├── __init__.py
│   ├── __main__.py
│   ├── config.py
│   ├── models.py
│   ├── collectors/
│   │   ├── base.py
│   │   ├── greenhouse.py
│   │   └── adzuna.py
│   ├── processing/
│   │   ├── normalizer.py
│   │   ├── deduplicator.py
│   │   ├── freshness.py
│   │   └── filters.py
│   ├── matching/
│   │   ├── provider.py
│   │   ├── analyzer.py
│   │   ├── eligibility.py
│   │   ├── scoring.py
│   │   └── prompts/
│   ├── repositories/
│   │   ├── database.py
│   │   ├── jobs.py
│   │   ├── applications.py
│   │   └── notifications.py
│   ├── services/
│   │   ├── pipeline.py
│   │   ├── delivery.py
│   │   └── tracking.py
│   └── bot/
│       ├── telegram.py
│       └── handlers.py
├── migrations/
│   └── 001_initial.sql
├── config/
│   ├── candidate.example.json
│   ├── search.example.yaml
│   └── companies.example.yaml
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
├── docs/
│   ├── adr/
│   └── source-evaluation.md
├── data/                       # Local runtime data; ignored by Git
├── .github/workflows/ci.yml
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

Create modules only when needed. Record significant architectural choices in short Architecture Decision Records (ADRs) describing context, alternatives, decision and consequences.

## Development roadmap

All tasks below are planned. Each milestone has a demonstrable outcome and should be committed separately. Mark a task complete only once its acceptance criteria are met.

### M0 — Bootstrap and source feasibility

- [ ] Initialize the repository, virtual environment, dependency configuration and `.gitignore`.
- [ ] Add synthetic candidate data and environment variable examples.
- [ ] Identify real employer board identifiers and request Adzuna evaluation credentials.
- [ ] Run read-only API experiments against two permitted sources; document request limits, fields, coverage and restrictions.
- [ ] Select the initial source pair or replace any source that fails the feasibility gate.

**Definition of done:** reproducible read-only requests to two independent sources; at least one real relevant internship retrieved across the selected sources; coverage and missing fields documented. No credentials or third-party job payloads are committed.

### M1 — Collection and persistence

- [ ] Implement a common source adapter contract and typed job model.
- [ ] Normalize records from the selected providers.
- [ ] Add SQLite migrations, repositories and collection-run tracking.
- [ ] Implement source-level upserts and conservative cross-source deduplication.
- [ ] Add freshness verification and deterministic location/contract filters.
- [ ] Test malformed data, pagination, duplicate records and partial failures.

**Definition of done:** repeated collection does not create duplicate source records; jobs survive restarts; a failed provider does not corrupt existing records or falsely close vacancies.

### M2 — Matching and AI integration

- [ ] Define candidate profile and requirement schemas.
- [ ] Implement a mock AI provider and a real provider adapter.
- [ ] Version prompts and validate structured evidence.
- [ ] Implement eligibility rules, deterministic scoring and review routing.
- [ ] Add caching, token limits and budget controls.
- [ ] Evaluate results on a manually labeled job sample.

**Definition of done:** repeatable scoring, traceable evidence and no unsupported education claims in the evaluation sample; unknown mandatory criteria are routed to review; provider failures do not block collection.

### M3 — Telegram and application tracking

- [ ] Create and configure a private Telegram bot.
- [ ] Implement daily digest, job details, save, dismiss and application status commands.
- [ ] Persist notification delivery state and callback actions.
- [ ] Record application events and expose basic statistics.
- [ ] Test unauthorized access, duplicate callbacks and delivery failures.

**Definition of done:** the user can receive a real prioritized internship, open its source, save it, mark it as applied and recover the resulting history after restarting the application.

### M4 — Automation and MVP release

- [ ] Schedule collection in the `Europe/Paris` timezone and prevent overlapping runs.
- [ ] Add structured logs, degraded-source reporting and persistent retries.
- [ ] Document backup and restore, configuration and common failures.
- [ ] Add CI checks, run end-to-end tests and document known limitations.
- [ ] Record a synthetic-data demo and publish the `v0.1.0` release.

**Definition of done:** the complete workflow runs on a configured machine without manual collection steps; missing alerts can be diagnosed; secrets are absent from Git; all required tests pass. Document that a powered-off machine cannot execute scheduled jobs.

### Post-MVP milestones

| Version | Focus | Deliverable |
| --- | --- | --- |
| v0.2 | Coverage and analytics | More authorized sources, email imports, curated social-impact employers, funnel and source reports |
| v0.3 | CV assistant | Evidence-based CV tailoring and cover-letter drafts, with explicit human approval |
| v0.4 | Deployment and integration | Docker, optional n8n workflows, operational monitoring and hosted execution |

## Getting started

The project is currently in the design phase. The following commands initialize a development environment; they do not yet start a working bot.

### 1. Initialize the local project

If starting from an empty directory on Ubuntu or another Linux system:

```bash
mkdir StageHunter-AI
cd StageHunter-AI
git init
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

Place this `README.md` in the repository root. Add project metadata and dependency configuration in M0. If `venv` is unavailable, install the matching Python venv package for your distribution.

### 2. Planned environment configuration

The committed `.env.example` should contain placeholders only:

```dotenv
ADZUNA_APP_ID=
ADZUNA_APP_KEY=
TELEGRAM_BOT_TOKEN=
TELEGRAM_ALLOWED_USER_ID=
TELEGRAM_CHAT_ID=
LLM_API_KEY=
LLM_MODEL=
LLM_ENABLED=false
LLM_MAX_JOBS_PER_RUN=30
LLM_MONTHLY_BUDGET_USD=5
APP_TIMEZONE=Europe/Paris
DATABASE_PATH=data/stagehunter.db
CANDIDATE_PROFILE_PATH=config/candidate.local.json
```

The actual `.env`, `config/*.local.*`, `.venv/`, `data/`, logs, CVs and personal exports must be ignored by Git. Implement environment validation and secret loading before using any credentials. The budget value is an initial configurable target, not a provider pricing guarantee.

### 3. Planned application commands

These interfaces are implementation targets, not working commands yet:

```bash
python -m app init-db
python -m app collect
python -m app analyze
python -m app digest
python -m app run-once
python -m app bot
pytest -q
ruff check .
```

The `run-once` command will orchestrate collection, filtering, analysis and delivery without starting the Telegram polling loop. The `bot` command will handle user interaction. Setup instructions will be updated as these entry points become available.

## Testing and evaluation

Testing must cover both traditional software correctness and AI output quality.

| Test level | Examples |
| --- | --- |
| Unit | Contract detection, normalized URL identity, score boundaries, evidence coverage, eligibility precedence and status transitions |
| Integration | Mocked API responses, migrations, foreign keys, repeat collection, notification queue and rollback behavior |
| Failure scenarios | Rate limits, timeouts, truncated feeds, malformed AI JSON, invalid evidence, partial runs, Telegram retry |
| Security | Unauthorized Telegram user, secret leakage, injected instructions in job text, invalid URLs |
| End-to-end | Two sources → SQLite → matching → digest → application event; restart and rerun |
| AI evaluation | Manually labeled French and English examples covering educational ambiguity, hard conflicts, partial descriptions and relevant skills |

Use synthetic or explicitly permitted, redacted fixtures in CI. Tests must not require live credentials, paid model calls or an actual Telegram chat.

### Initial quality targets

The following are proposed MVP targets, not measured results:

- 100% of returned AI results are schema-valid before entering the matching engine.
- Zero unsupported claims of degrees or professional experience in the manually reviewed evaluation set.
- Zero false closures in simulated failed or partial collection runs.
- No additional source records when the same input is processed twice.
- At least 80% of the top 10 ranked vacancies are manually judged relevant on the initial labeled sample, when at least 10 eligible examples are available.

Start with 30–50 representative listings labeled by the candidate, including difficult negatives and ambiguous education requirements. Measure precision at 10, duplicate detection precision/recall, eligibility disagreements, evidence validity and cost per analysis. Review false negatives and adjust the rules. Small samples and subjective labels limit generalization; the evaluation is a baseline, not a claim of market-wide accuracy.

### Product analytics

Track unique vacancies discovered, shortlisted, applications submitted, replies, interviews, offers and rejections. Compare sources and role families, and record CV versions where applicable. Use a consistent attribution policy (e.g. first discovery source, with additional sources retained). Define interview conversion as unique applications with at least one interview divided by submitted applications in the same cohort. Pending outcomes are not rejections. Report counts alongside rates and avoid interpreting small cohorts as causal evidence.

## Cost and deployment

Start locally with SQLite and a scheduled command. No paid infrastructure is required for local experimentation, but electricity, machine availability, source quotas and external AI charges still matter.

LLM cost estimate:

```text
monthly_cost = analyses_per_month × (
    average_input_tokens × input_price_per_million +
    average_output_tokens × output_price_per_million
) / 1,000,000
```

Filter and deduplicate before calling the model. Reuse valid cached results, limit input size while preserving important requirements, and record provider-reported token usage. Enforce local budget caps before requests and stop or defer analysis when the remaining budget is insufficient; retries and in-flight requests may introduce small discrepancies. Verify actual provider pricing and account-level limits separately.

For continuous operation, migrate the same application to a small always-on host after the MVP is stable. Keep the SQLite database on persistent local storage, configure automatic restarts and backups, and maintain a single polling consumer and non-overlapping scheduled jobs. Docker packaging is optional and should not precede the working pipeline.

## Future improvements

- Authorized email alert ingestion and employer-reply classification, with user confirmation before changing statuses.
- Configurable commute-time matching using an approved transport data source.
- A broader registry of social-impact and public-interest employers.
- Analytics dashboard with application funnels and time-to-response distributions.
- Evidence-grounded CV adaptation with side-by-side changes and no invented qualifications.
- Model and prompt comparison, multilingual ranking and candidate feedback.
- Optional n8n integration for peripheral workflows.

## Project principles

StageHunter AI is designed to support thoughtful applications rather than maximize their volume. Reliable data, transparent reasoning, candidate autonomy, privacy and maintainable software take precedence over adding more AI features.

## License and data rights

A source-code license will be selected before public distribution. Third-party job listings, API responses, provider trademarks and candidate information remain subject to their respective rights and terms. Public demos will use synthetic data, not a redistributed job database.

## Следующий этап — адаптация CV под выбранную вакансию

1. Владелец выбирает вакансию и локальный исходник CV. Хранить оригинал отдельно от базы вакансий, исключить из Git и журналов. Объяснить, что загрузка через Telegram передаёт документ Telegram.
2. Сравнить требования с подтверждёнными фактами. Предложить изменения формулировок и порядка пунктов. Для каждой правки показать исходный текст, вариант, основание в CV и требование вакансии. Недостающие факты вынести в вопросы. Запретить выдуманные навыки, цифры, опыт и дипломы.
3. По умолчанию обрабатывать локально. Перед передачей внешней модели показать точный состав данных и запросить отдельное согласие. Текст вакансии и документа считать недоверенными данными.
4. Дать владельцу принять или отклонить каждое изменение, сохранить отдельную версию и удалить черновики. Оригинал сохранять без изменений. Отправка работодателю остаётся ручной.
5. Проверить на синтетических CV отсутствие выдуманных фактов, изоляцию чужого чата, отказ модели, отмену и повторное открытие черновика.
