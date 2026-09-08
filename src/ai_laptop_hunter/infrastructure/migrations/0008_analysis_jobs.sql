BEGIN IMMEDIATE;

CREATE TABLE analysis_jobs (
    id INTEGER PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES advertisements(listing_id) ON DELETE CASCADE,
    snapshot_id INTEGER NOT NULL UNIQUE REFERENCES listing_snapshots(id) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK (
        status IN ('pending', 'running', 'succeeded', 'failed', 'ineligible')
    ),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    available_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT,
    analysis_run_id INTEGER REFERENCES analysis_runs(id) ON DELETE SET NULL,
    last_error TEXT
);

INSERT INTO analysis_jobs (
    listing_id, snapshot_id, status, attempt_count, available_at, created_at,
    completed_at, analysis_run_id
)
SELECT
    snapshots.listing_id,
    snapshots.id,
    CASE
        WHEN latest_analysis.id IS NOT NULL THEN 'succeeded'
        WHEN advertisements.eligibility_status IN ('eligible', 'unknown_seller') THEN 'pending'
        ELSE 'ineligible'
    END,
    CASE WHEN latest_analysis.id IS NULL THEN 0 ELSE 1 END,
    strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'),
    snapshots.observed_at,
    CASE WHEN latest_analysis.id IS NULL THEN NULL ELSE latest_analysis.completed_at END,
    latest_analysis.id
FROM listing_snapshots AS snapshots
JOIN advertisements ON advertisements.listing_id = snapshots.listing_id
LEFT JOIN analysis_runs AS latest_analysis
    ON latest_analysis.id = (
        SELECT MAX(candidate.id)
        FROM analysis_runs AS candidate
        WHERE candidate.snapshot_id = snapshots.id
    );

CREATE INDEX idx_analysis_jobs_status_available
    ON analysis_jobs(status, available_at, id);

COMMIT;
