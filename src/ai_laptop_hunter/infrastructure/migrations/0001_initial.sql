BEGIN IMMEDIATE;

CREATE TABLE advertisements (
    listing_id TEXT PRIMARY KEY,
    source_url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    description TEXT,
    current_price_minor INTEGER CHECK (current_price_minor IS NULL OR current_price_minor >= 0),
    currency_code TEXT,
    location_text TEXT,
    published_at_text TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'removed', 'unknown')),
    manufacturer TEXT,
    product_line TEXT,
    model TEXT,
    cpu TEXT,
    cpu_generation TEXT,
    cpu_cores INTEGER CHECK (cpu_cores IS NULL OR cpu_cores > 0),
    cpu_threads INTEGER CHECK (cpu_threads IS NULL OR cpu_threads > 0),
    ram_gb INTEGER CHECK (ram_gb IS NULL OR ram_gb > 0),
    ram_type TEXT,
    ssd_gb INTEGER CHECK (ssd_gb IS NULL OR ssd_gb >= 0),
    storage_type TEXT,
    hdd_gb INTEGER CHECK (hdd_gb IS NULL OR hdd_gb >= 0),
    display_size_inches REAL CHECK (display_size_inches IS NULL OR display_size_inches > 0),
    display_resolution TEXT,
    display_panel_type TEXT,
    display_refresh_hz INTEGER CHECK (display_refresh_hz IS NULL OR display_refresh_hz > 0),
    integrated_gpu TEXT,
    discrete_gpu TEXT,
    gpu_fault_flag INTEGER NOT NULL DEFAULT 0 CHECK (gpu_fault_flag IN (0, 1)),
    battery_text TEXT,
    included_items_text TEXT,
    analysis_notes TEXT,
    market_deviation_percent REAL,
    liquidity_score REAL CHECK (liquidity_score IS NULL OR liquidity_score BETWEEN 0 AND 100),
    category TEXT,
    photo_count INTEGER NOT NULL DEFAULT 0 CHECK (photo_count >= 0),
    ocr_character_count INTEGER NOT NULL DEFAULT 0 CHECK (ocr_character_count >= 0),
    rating INTEGER CHECK (rating IS NULL OR rating BETWEEN 0 AND 100),
    analysis_confidence REAL CHECK (analysis_confidence IS NULL OR analysis_confidence BETWEEN 0 AND 1),
    rating_calculated_at TEXT
);

CREATE TABLE listing_snapshots (
    id INTEGER PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES advertisements(listing_id) ON DELETE CASCADE,
    observed_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    price_minor INTEGER CHECK (price_minor IS NULL OR price_minor >= 0),
    currency_code TEXT,
    published_at_text TEXT,
    photo_urls_json TEXT NOT NULL,
    UNIQUE (listing_id, content_hash)
);

CREATE TABLE price_history (
    id INTEGER PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES advertisements(listing_id) ON DELETE CASCADE,
    observed_at TEXT NOT NULL,
    previous_price_minor INTEGER NOT NULL CHECK (previous_price_minor >= 0),
    new_price_minor INTEGER NOT NULL CHECK (new_price_minor >= 0),
    currency_code TEXT NOT NULL,
    change_percent REAL NOT NULL
);

CREATE TABLE analysis_runs (
    id INTEGER PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES advertisements(listing_id) ON DELETE CASCADE,
    snapshot_id INTEGER NOT NULL REFERENCES listing_snapshots(id) ON DELETE RESTRICT,
    analyzer_version TEXT NOT NULL,
    rating_version TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    rating INTEGER CHECK (rating IS NULL OR rating BETWEEN 0 AND 100),
    explanation_json TEXT NOT NULL,
    extracted_attributes_json TEXT NOT NULL
);

CREATE TABLE notifications (
    id INTEGER PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES advertisements(listing_id) ON DELETE CASCADE,
    snapshot_id INTEGER REFERENCES listing_snapshots(id) ON DELETE SET NULL,
    notification_type TEXT NOT NULL,
    channel TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('pending', 'sent', 'failed')),
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    failure_reason TEXT
);

CREATE TABLE deals (
    id INTEGER PRIMARY KEY,
    manufacturer TEXT NOT NULL,
    model TEXT NOT NULL,
    cpu TEXT NOT NULL,
    ram_gb INTEGER NOT NULL CHECK (ram_gb > 0),
    ssd_gb INTEGER NOT NULL CHECK (ssd_gb >= 0),
    purchase_price_minor INTEGER NOT NULL CHECK (purchase_price_minor >= 0),
    sale_price_minor INTEGER NOT NULL CHECK (sale_price_minor >= 0),
    currency_code TEXT NOT NULL,
    comment TEXT,
    deal_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE knowledge_cache (
    cache_key TEXT PRIMARY KEY,
    schema_version TEXT NOT NULL,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE application_logs (
    id INTEGER PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    module TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('INFO', 'WARNING', 'ERROR', 'CRITICAL')),
    message TEXT NOT NULL
);

CREATE INDEX idx_advertisements_model ON advertisements(model);
CREATE INDEX idx_advertisements_cpu ON advertisements(cpu);
CREATE INDEX idx_advertisements_location ON advertisements(location_text);
CREATE INDEX idx_advertisements_rating ON advertisements(rating);
CREATE INDEX idx_advertisements_last_seen_at ON advertisements(last_seen_at);
CREATE INDEX idx_listing_snapshots_listing_observed ON listing_snapshots(listing_id, observed_at);
CREATE INDEX idx_price_history_listing_observed ON price_history(listing_id, observed_at);
CREATE INDEX idx_analysis_runs_listing_completed ON analysis_runs(listing_id, completed_at);
CREATE INDEX idx_notifications_listing_created ON notifications(listing_id, created_at);

COMMIT;
