BEGIN IMMEDIATE;

CREATE TABLE sellers (
    internal_id INTEGER PRIMARY KEY,
    platform TEXT NOT NULL,
    identity_key TEXT NOT NULL UNIQUE,
    platform_seller_id TEXT,
    profile_url TEXT,
    display_name TEXT,
    normalized_name TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    total_seen_listings INTEGER NOT NULL DEFAULT 0 CHECK (total_seen_listings >= 0),
    active_seen_listings INTEGER NOT NULL DEFAULT 0 CHECK (active_seen_listings >= 0),
    laptop_listing_count INTEGER NOT NULL DEFAULT 0 CHECK (laptop_listing_count >= 0),
    other_listing_count INTEGER NOT NULL DEFAULT 0 CHECK (other_listing_count >= 0),
    cities_json TEXT NOT NULL DEFAULT '[]',
    seller_type TEXT NOT NULL DEFAULT 'unknown' CHECK (seller_type IN ('unknown', 'private', 'likely_commercial', 'commercial')),
    commercial_score INTEGER CHECK (commercial_score IS NULL OR commercial_score BETWEEN 0 AND 100),
    commercial_confidence REAL CHECK (commercial_confidence IS NULL OR commercial_confidence BETWEEN 0 AND 1),
    blacklist_status INTEGER NOT NULL DEFAULT 0 CHECK (blacklist_status IN (0, 1)),
    whitelist_status INTEGER NOT NULL DEFAULT 0 CHECK (whitelist_status IN (0, 1)),
    blacklist_reason TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE seller_observations (
    id INTEGER PRIMARY KEY,
    seller_id INTEGER NOT NULL REFERENCES sellers(internal_id) ON DELETE CASCADE,
    listing_id TEXT REFERENCES advertisements(listing_id) ON DELETE SET NULL,
    observed_at TEXT NOT NULL,
    city_text TEXT,
    is_laptop INTEGER NOT NULL CHECK (is_laptop IN (0, 1)),
    title_fingerprint TEXT,
    description_fingerprint TEXT,
    eligibility_status TEXT NOT NULL CHECK (eligibility_status IN ('eligible', 'filtered_blacklist', 'filtered_commercial', 'unknown_seller'))
);

CREATE TABLE seller_classifications (
    id INTEGER PRIMARY KEY,
    seller_id INTEGER NOT NULL REFERENCES sellers(internal_id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK (source IN ('automatic', 'manual_blacklist', 'manual_whitelist')),
    commercial_score INTEGER CHECK (commercial_score IS NULL OR commercial_score BETWEEN 0 AND 100),
    commercial_confidence REAL CHECK (commercial_confidence IS NULL OR commercial_confidence BETWEEN 0 AND 1),
    reasons_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

ALTER TABLE advertisements ADD COLUMN seller_id INTEGER REFERENCES sellers(internal_id) ON DELETE SET NULL;
ALTER TABLE advertisements ADD COLUMN eligibility_status TEXT NOT NULL DEFAULT 'eligible' CHECK (eligibility_status IN ('eligible', 'filtered_blacklist', 'filtered_commercial', 'unknown_seller'));
ALTER TABLE advertisements ADD COLUMN eligibility_reason TEXT;

CREATE INDEX idx_sellers_platform_identity ON sellers(platform, identity_key);
CREATE INDEX idx_sellers_eligibility ON sellers(blacklist_status, whitelist_status, commercial_score);
CREATE INDEX idx_seller_observations_seller_time ON seller_observations(seller_id, observed_at);
CREATE INDEX idx_seller_classifications_seller_time ON seller_classifications(seller_id, created_at);
CREATE INDEX idx_advertisements_seller_eligibility ON advertisements(seller_id, eligibility_status);

COMMIT;
