BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    first_seen_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS job_links (
    canonical_url TEXT PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id)
);
CREATE TABLE IF NOT EXISTS job_sources (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    provider TEXT NOT NULL,
    scope TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT NOT NULL,
    contract_hint TEXT NOT NULL,
    description TEXT NOT NULL,
    description_complete INTEGER NOT NULL CHECK (description_complete IN (0, 1)),
    url TEXT NOT NULL,
    published_at TEXT,
    updated_at TEXT,
    authoritative INTEGER NOT NULL CHECK (authoritative IN (0, 1)),
    status TEXT NOT NULL CHECK (status IN ('active', 'unknown', 'closed')),
    missing_count INTEGER NOT NULL DEFAULT 0 CHECK (missing_count >= 0),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_checked_at TEXT NOT NULL,
    UNIQUE (provider, scope, external_id)
);
CREATE INDEX IF NOT EXISTS sources_job_idx ON job_sources(job_id);
CREATE INDEX IF NOT EXISTS sources_board_idx ON job_sources(provider, scope, status);
CREATE TABLE IF NOT EXISTS collection_runs (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    scope TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'partial', 'failed')),
    complete INTEGER NOT NULL DEFAULT 0,
    found INTEGER NOT NULL DEFAULT 0,
    new_jobs INTEGER NOT NULL DEFAULT 0,
    refreshed INTEGER NOT NULL DEFAULT 0,
    merged INTEGER NOT NULL DEFAULT 0,
    conflicts INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE TABLE IF NOT EXISTS source_observations (
    run_id INTEGER NOT NULL REFERENCES collection_runs(id),
    job_source_id INTEGER NOT NULL REFERENCES job_sources(id),
    observed_at TEXT NOT NULL,
    observation TEXT NOT NULL CHECK (observation IN ('seen', 'missing')),
    PRIMARY KEY (run_id, job_source_id)
);
PRAGMA user_version = 1;
COMMIT;
