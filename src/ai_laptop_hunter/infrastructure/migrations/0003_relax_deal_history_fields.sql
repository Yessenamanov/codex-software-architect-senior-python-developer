BEGIN IMMEDIATE;

-- A historical deal can be held or lost, so a sale price and all hardware fields
-- must remain unknown until the user records them. Rebuild instead of changing
-- the already-applied initial migration.
ALTER TABLE deals RENAME TO deals_legacy;
ALTER TABLE deal_costs RENAME TO deal_costs_legacy;
ALTER TABLE negotiations RENAME TO negotiations_legacy;

CREATE TABLE deals (
    id INTEGER PRIMARY KEY,
    source_listing_id TEXT REFERENCES advertisements(listing_id) ON DELETE SET NULL,
    source_url TEXT,
    manufacturer TEXT,
    model TEXT NOT NULL,
    cpu TEXT,
    ram_gb INTEGER CHECK (ram_gb IS NULL OR ram_gb > 0),
    ssd_gb INTEGER CHECK (ssd_gb IS NULL OR ssd_gb >= 0),
    asking_price_minor INTEGER CHECK (asking_price_minor IS NULL OR asking_price_minor >= 0),
    purchase_price_minor INTEGER CHECK (purchase_price_minor IS NULL OR purchase_price_minor >= 0),
    quick_sale_value_minor INTEGER CHECK (quick_sale_value_minor IS NULL OR quick_sale_value_minor >= 0),
    sale_price_minor INTEGER CHECK (sale_price_minor IS NULL OR sale_price_minor >= 0),
    currency_code TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'held', 'closed_sold', 'closed_lost')),
    comment TEXT,
    deal_date TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

INSERT INTO deals (
    id, source_listing_id, source_url, manufacturer, model, cpu, ram_gb, ssd_gb,
    asking_price_minor, purchase_price_minor, quick_sale_value_minor, sale_price_minor,
    currency_code, status, comment, deal_date, created_at, updated_at
)
SELECT
    id, source_listing_id, source_url, manufacturer, model, cpu, ram_gb, ssd_gb,
    asking_price_minor, purchase_price_minor, quick_sale_value_minor, sale_price_minor,
    currency_code, status, comment, deal_date, created_at, updated_at
FROM deals_legacy;

CREATE TABLE deal_costs (
    id INTEGER PRIMARY KEY,
    deal_id INTEGER NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    cost_type TEXT NOT NULL CHECK (cost_type IN ('repair', 'upgrade', 'risk_reserve', 'other')),
    amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0),
    currency_code TEXT NOT NULL,
    note TEXT,
    incurred_at TEXT NOT NULL
);

INSERT INTO deal_costs (id, deal_id, cost_type, amount_minor, currency_code, note, incurred_at)
SELECT id, deal_id, cost_type, amount_minor, currency_code, note, incurred_at
FROM deal_costs_legacy;

CREATE TABLE negotiations (
    id INTEGER PRIMARY KEY,
    deal_id INTEGER NOT NULL UNIQUE REFERENCES deals(id) ON DELETE CASCADE,
    listing_price_minor INTEGER NOT NULL CHECK (listing_price_minor >= 0),
    first_offer_minor INTEGER CHECK (first_offer_minor IS NULL OR first_offer_minor >= 0),
    counter_offer_minor INTEGER CHECK (counter_offer_minor IS NULL OR counter_offer_minor >= 0),
    final_purchase_price_minor INTEGER CHECK (final_purchase_price_minor IS NULL OR final_purchase_price_minor >= 0),
    currency_code TEXT NOT NULL,
    negotiation_notes TEXT,
    seller_characteristics_json TEXT,
    listing_age_days_at_purchase INTEGER CHECK (listing_age_days_at_purchase IS NULL OR listing_age_days_at_purchase >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

INSERT INTO negotiations (
    id, deal_id, listing_price_minor, first_offer_minor, counter_offer_minor,
    final_purchase_price_minor, currency_code, negotiation_notes,
    seller_characteristics_json, listing_age_days_at_purchase, created_at, updated_at
)
SELECT
    id, deal_id, listing_price_minor, first_offer_minor, counter_offer_minor,
    final_purchase_price_minor, currency_code, negotiation_notes,
    seller_characteristics_json, listing_age_days_at_purchase, created_at, updated_at
FROM negotiations_legacy;

DROP TABLE negotiations_legacy;
DROP TABLE deal_costs_legacy;
DROP TABLE deals_legacy;

CREATE INDEX idx_deal_costs_deal_id ON deal_costs(deal_id);
CREATE INDEX idx_negotiations_listing_price_minor ON negotiations(listing_price_minor);

COMMIT;
