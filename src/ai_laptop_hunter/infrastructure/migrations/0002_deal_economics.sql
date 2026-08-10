BEGIN IMMEDIATE;

ALTER TABLE deals ADD COLUMN source_listing_id TEXT;
ALTER TABLE deals ADD COLUMN source_url TEXT;
ALTER TABLE deals ADD COLUMN asking_price_minor INTEGER CHECK (asking_price_minor IS NULL OR asking_price_minor >= 0);
ALTER TABLE deals ADD COLUMN quick_sale_value_minor INTEGER CHECK (quick_sale_value_minor IS NULL OR quick_sale_value_minor >= 0);
ALTER TABLE deals ADD COLUMN status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'held', 'closed_sold', 'closed_lost'));

CREATE TABLE deal_costs (
    id INTEGER PRIMARY KEY,
    deal_id INTEGER NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    cost_type TEXT NOT NULL CHECK (cost_type IN ('repair', 'upgrade', 'risk_reserve', 'other')),
    amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0),
    currency_code TEXT NOT NULL,
    note TEXT,
    incurred_at TEXT NOT NULL
);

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

CREATE INDEX idx_deal_costs_deal ON deal_costs(deal_id);
CREATE INDEX idx_negotiations_listing_price ON negotiations(listing_price_minor);

COMMIT;
