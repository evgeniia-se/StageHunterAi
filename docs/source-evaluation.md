# Source evaluation — M0

Date of documentation review: 2026-12-17.

All live API integration tests remain pending. The example boards below were identified through public career-page links; a visible career page is not proof of API accessibility or matching coverage.

| Provider | Documented reading interface | Scope / uncertainty |
| --- | --- | --- |
| Greenhouse | [Job Board API](https://docs.greenhouse.io/job-board.html), `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true` | One employer board. No authentication required for this read endpoint. Uses job ID, title, location, updated timestamp, URL, content and meta total. Updated time is not publication time. |
| Lever | [Postings API](https://github.com/lever/postings-api), `GET https://api.lever.co/v0/postings/{site}?mode=json&skip=0&limit=100` (EU alternative `api.eu.lever.co`) | One employer. Page until short/empty result; cap requests and avoid closing on truncation or duplicate page. |
| Adzuna | [Search API](https://developer.adzuna.com/docs/search) and [terms](https://developer.adzuna.com/docs/terms_of_service) | France-wide search, credentials required. Optional and disabled until access/terms, quotas, attribution, retention, coverage and external processing requirements are understood. Description is a snippet. Never infer closure from missing search results. |

## Initial employer boards

| Employer | Board page | Reason for initial experiment |
| --- | --- | --- |
| Dataiku | https://job-boards.greenhouse.io/dataiku | Data/AI and software |
| Artefact | https://job-boards.greenhouse.io/artefactjobs | Data and IT consulting |
| Mirakl Labs | https://job-boards.greenhouse.io/mirakllabs | Software engineering |
| Theodo | https://jobs.lever.co/theodo | Software, data and consulting |
| DiliTrust | https://jobs.lever.co/dilitrust | Software, operations and business analysis |

These are seed boards for technical feasibility, not endorsements, eligibility determinations, or verified open vacancies. Coverage of nonprofits and socially useful organizations remains limited; expand with verified sources such as permitted alerts from Jobs that make sense and curated nonprofit employer pages.

## Live validation checklist

1. Confirm current permitted personal use, limits, data retention and attribution terms and whether third-party LLM processing is permitted.
2. Run `python -m app collect --source greenhouse`, then `python -m app collect --source lever`.
3. Inspect `python -m app runs` for each provider, including complete/partial status and counts. Check sample URLs manually.
4. Inspect `python -m app list` and `python -m app list --review`. Verify location, contract type, description completeness and any educational requirements manually.
5. Run both again. Confirm repeated identities refresh rather than inflate counts.
6. Record coverage: number of successful independent providers, total records, internship matches, unknown location/contract cases, source-specific fields, and limitations.

### Preparation environment check

Official documentation and public career pages were reviewed. Direct live HTTP verification in the restricted preparation environment could not be completed (the environment uses a SOCKS proxy and lacks the optional SOCKS HTTPX dependency; the environment also restricts network hosts). The offline tests exercise mock API responses instead. Adzuna credentials were neither requested nor supplied. The milestone is **not** marked fully validated.
