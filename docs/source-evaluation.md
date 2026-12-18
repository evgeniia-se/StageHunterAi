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

## v0.0.2 source expansion — 2026-12-18

Greenhouse and Lever were validated on the user's Ubuntu machine: 108 Greenhouse records and 166 Lever records, 274 unique records in total. A second Greenhouse collection refreshed all 108 without creating duplicate IDs.

### Ashby

- Documentation: https://developers.ashbyhq.com/docs/public-job-posting-api
- Public reading endpoint: `GET https://api.ashbyhq.com/posting-api/job-board/{JOB_BOARD_NAME}`.
- The documented response version is "1". Use `jobUrl`'s stable UUID as the source identifier; `publishedAt` represents last publication. Include primary and secondary locations, and use `employmentType` as a hint rather than an infallible contract classification.
- Exclude `isListed = false` entries. Unexpected response shape, version, missing visibility or malformed visible rows must not justify closure of unseen ads.
- Board references below were confirmed by public career-page links. No direct live API response is claimed until the local smoke test.

| Employer | Provider / slug | Example public career-page evidence | Mission-area tag |
| --- | --- | --- | --- |
| Doctolib | Ashby / doctolib | https://jobs.ashbyhq.com/doctolib | Healthcare access |
| Alan | Ashby / alan | https://jobs.ashbyhq.com/alan | Healthcare and prevention |
| Back Market | Ashby / backmarket | https://jobs.ashbyhq.com/backmarket | Circular economy |
| Qonto | Ashby / qonto | https://jobs.ashbyhq.com/qonto | — |
| Pennylane | Ashby / pennylane | https://jobs.ashbyhq.com/pennylane | — |
| 360Learning | Lever / 360learning | https://jobs.lever.co/360learning | Education technology |
| Ekimetrics | Lever / ekimetrics | https://jobs.lever.co/ekimetrics | — |
| Vestiaire Collective | Lever / vestiairecollective | https://jobs.lever.co/vestiairecollective | Circular economy |

The mission-area tags are editorial preferences based on the described activity, not certification or proof of individual role impact. These companies include established technology firms; not all are nonprofits. Source availability and current vacancies are dynamic.

### Nonprofit and public-interest watchlist (manual for now)

| Source | Career page | Next integration decision |
| --- | --- | --- |
| Croix-Rouge française | https://www.croix-rouge.fr/jobs | Confirm an authorized recruitment data feed or alerts |
| Emmaüs Connect | https://emmaus-connect.org/offres-emploi/ | Review permitted alerts or manual imports |
| Jobs that make sense | https://jobs.makesense.org/ | Investigate official authorized alerts |
| PASS – Fonction publique | https://www.pass.fonction-publique.gouv.fr/ | Investigate authorized public-sector offers feed |

Do not treat these sources as automatically connected. No undocumented endpoint, login bypass, or scraping workaround was implemented.

### Adzuna

Adzuna's [terms](https://developer.adzuna.com/docs/terms_of_service) explicitly cover personal job search and evaluation access; quotas and continuing access depend on the account and terms. Multiple configurable queries may overlap. The adapter deduplicates identical source IDs and validates logical page budgets. Credentials remain private and the source is disabled by default; live testing requires the user's own account.
