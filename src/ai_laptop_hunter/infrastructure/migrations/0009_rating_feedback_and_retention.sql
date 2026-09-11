BEGIN IMMEDIATE;

CREATE TABLE listing_label_events (
    id INTEGER PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES advertisements(listing_id) ON DELETE CASCADE,
    label TEXT NOT NULL CHECK (label IN ('hot', 'potential', 'ordinary', 'bad')),
    reason_code TEXT NOT NULL CHECK (
        reason_code IN ('price', 'hardware', 'condition', 'liquidity', 'seller', 'other')
    ),
    notes TEXT,
    labelled_at TEXT NOT NULL
);

CREATE INDEX idx_listing_label_events_listing_time
    ON listing_label_events(listing_id, labelled_at, id);

ALTER TABLE advertisements ADD COLUMN source_redacted_at TEXT;
ALTER TABLE listing_snapshots ADD COLUMN source_redacted_at TEXT;

CREATE TABLE source_retention_runs (
    id INTEGER PRIMARY KEY,
    cutoff_at TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    listings_redacted INTEGER NOT NULL CHECK (listings_redacted >= 0),
    snapshots_redacted INTEGER NOT NULL CHECK (snapshots_redacted >= 0)
);

COMMIT;
