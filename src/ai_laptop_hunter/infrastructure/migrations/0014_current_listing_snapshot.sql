BEGIN IMMEDIATE;

-- Creation order cannot prove the current observation after content deduplication.
-- Legacy rows stay NULL until a real observation establishes their exact identity.
ALTER TABLE advertisements ADD COLUMN current_snapshot_id INTEGER
    REFERENCES listing_snapshots(id) ON DELETE RESTRICT;

COMMIT;
