BEGIN IMMEDIATE;

CREATE TABLE deal_evaluation_batches (
    id INTEGER PRIMARY KEY,
    evaluated_at TEXT NOT NULL,
    evaluator_version TEXT NOT NULL,
    policy_schema_version TEXT NOT NULL,
    policy_sha256 TEXT NOT NULL,
    hardware_catalog_schema_version TEXT NOT NULL,
    hardware_catalog_sha256 TEXT NOT NULL,
    scope_json TEXT NOT NULL,
    input_sha256 TEXT NOT NULL
);

CREATE TABLE deal_evaluations (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES deal_evaluation_batches(id) ON DELETE RESTRICT,
    listing_id TEXT NOT NULL REFERENCES advertisements(listing_id) ON DELETE RESTRICT,
    snapshot_id INTEGER REFERENCES listing_snapshots(id) ON DELETE RESTRICT,
    market_run_id TEXT,
    eligible INTEGER NOT NULL CHECK (eligible IN (0, 1)),
    exclusion_reason TEXT,
    band TEXT CHECK (band IS NULL OR band IN ('hot', 'potential', 'ordinary', 'bad')),
    asking_price_minor INTEGER,
    quick_sale_low_minor INTEGER,
    quick_sale_base_minor INTEGER,
    quick_sale_high_minor INTEGER,
    baseline_reserve_minor INTEGER,
    unit_repair_reserve_minor INTEGER,
    charger_accessory_reserve_minor INTEGER,
    known_extra_costs_minor INTEGER,
    all_in_cost_minor INTEGER,
    margin_low_minor INTEGER,
    margin_base_minor INTEGER,
    margin_high_minor INTEGER,
    liquidity TEXT NOT NULL,
    liquidity_source TEXT NOT NULL,
    market_confidence TEXT,
    evidence_confidence TEXT,
    condition_confidence TEXT NOT NULL,
    final_confidence TEXT,
    condition_risk TEXT NOT NULL,
    seller_risk TEXT NOT NULL,
    is_gaming INTEGER CHECK (is_gaming IS NULL OR is_gaming IN (0, 1)),
    stronger_candidate_count INTEGER,
    hard_reject_reasons_json TEXT NOT NULL,
    reserve_reasons_json TEXT NOT NULL,
    unknown_reasons_json TEXT NOT NULL,
    provenance_json TEXT NOT NULL,
    UNIQUE (batch_id, listing_id),
    CHECK ((eligible = 0 AND band IS NULL) OR eligible = 1)
);

CREATE INDEX idx_deal_evaluations_listing_history ON deal_evaluations(listing_id, batch_id DESC);
CREATE INDEX idx_deal_evaluations_band_batch ON deal_evaluations(batch_id DESC, band, eligible);

CREATE TRIGGER deal_evaluation_batches_no_update BEFORE UPDATE ON deal_evaluation_batches
BEGIN SELECT RAISE(ABORT, 'deal evaluation batches are append-only'); END;

CREATE TRIGGER deal_evaluation_batches_no_delete BEFORE DELETE ON deal_evaluation_batches
BEGIN SELECT RAISE(ABORT, 'deal evaluation batches are append-only'); END;

CREATE TRIGGER deal_evaluations_no_update BEFORE UPDATE ON deal_evaluations
BEGIN SELECT RAISE(ABORT, 'deal evaluations are append-only'); END;

CREATE TRIGGER deal_evaluations_no_delete BEFORE DELETE ON deal_evaluations
BEGIN SELECT RAISE(ABORT, 'deal evaluations are append-only'); END;

COMMIT;
