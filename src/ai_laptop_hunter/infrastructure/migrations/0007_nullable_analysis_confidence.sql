BEGIN IMMEDIATE;

CREATE TABLE analysis_runs_rebuilt (
    id INTEGER PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES advertisements(listing_id) ON DELETE CASCADE,
    snapshot_id INTEGER NOT NULL REFERENCES listing_snapshots(id) ON DELETE RESTRICT,
    analyzer_version TEXT NOT NULL,
    rating_version TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    confidence REAL CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    rating INTEGER CHECK (rating IS NULL OR rating BETWEEN 0 AND 100),
    explanation_json TEXT NOT NULL,
    extracted_attributes_json TEXT NOT NULL
);

INSERT INTO analysis_runs_rebuilt (
    id, listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
    confidence, rating, explanation_json, extracted_attributes_json
)
SELECT
    id, listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
    confidence, rating, explanation_json, extracted_attributes_json
FROM analysis_runs;

DROP TABLE analysis_runs;
ALTER TABLE analysis_runs_rebuilt RENAME TO analysis_runs;
CREATE INDEX idx_analysis_runs_listing_completed ON analysis_runs(listing_id, completed_at);

COMMIT;
