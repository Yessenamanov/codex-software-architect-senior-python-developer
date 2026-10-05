BEGIN IMMEDIATE;

-- Reversible owner-facing hide marker. Listing/evaluation/HUMAN history stays intact.
CREATE TABLE listing_archives (
    listing_id TEXT PRIMARY KEY REFERENCES advertisements(listing_id) ON DELETE RESTRICT,
    archived_at TEXT NOT NULL,
    reason TEXT NOT NULL CHECK (reason IN ('selected', 'age_threshold'))
);

COMMIT;
