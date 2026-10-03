BEGIN IMMEDIATE;

ALTER TABLE market_summaries ADD COLUMN source_scope TEXT NOT NULL
    DEFAULT 'legacy_unverified'
    CHECK (source_scope IN ('legacy_unverified', 'private_verified'));
ALTER TABLE advertisements ADD COLUMN seller_display_name TEXT;

CREATE INDEX idx_market_private_city ON market_summaries(source_scope, city_key);

CREATE TABLE collector_discovery (
    city_key TEXT PRIMARY KEY,
    scope_sha256 TEXT NOT NULL,
    next_page INTEGER NOT NULL CHECK (next_page >= 2)
);

-- The runner records the migration and commits this same transaction.
