BEGIN IMMEDIATE;

CREATE TABLE market_summaries (
    listing_id TEXT PRIMARY KEY,
    city_key TEXT NOT NULL,
    asking_price_minor INTEGER CHECK (asking_price_minor IS NULL OR asking_price_minor > 0),
    currency_code TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    title_sha256 TEXT NOT NULL,
    cpu TEXT,
    gpu TEXT,
    gpu_kind TEXT CHECK (gpu_kind IS NULL OR gpu_kind IN ('integrated', 'discrete')),
    ram_gb INTEGER CHECK (ram_gb IS NULL OR ram_gb > 0),
    ssd_gb INTEGER CHECK (ssd_gb IS NULL OR ssd_gb >= 0),
    brand TEXT,
    family TEXT,
    device_class TEXT,
    exact_model_key TEXT,
    evidence_quality TEXT NOT NULL CHECK (evidence_quality IN ('exact_summary', 'partial_summary', 'ambiguous')),
    parser_version TEXT NOT NULL,
    catalog_version TEXT NOT NULL,
    knowledge_version TEXT NOT NULL,
    last_run_id TEXT NOT NULL,
    search_minimum_price_minor INTEGER,
    search_maximum_price_minor INTEGER,
    search_bounds_known INTEGER NOT NULL CHECK (search_bounds_known IN (0, 1)),
    bounded_newest_first INTEGER NOT NULL CHECK (bounded_newest_first IN (0, 1))
);

CREATE INDEX idx_market_summaries_city_seen ON market_summaries(city_key, last_seen_at);

COMMIT;
