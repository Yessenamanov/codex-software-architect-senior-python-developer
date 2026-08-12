BEGIN IMMEDIATE;

CREATE TABLE deal_events (
    id INTEGER PRIMARY KEY,
    deal_id INTEGER NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL CHECK (event_type IN ('baseline', 'created', 'outcome_updated', 'cost_added')),
    occurred_at TEXT NOT NULL,
    status TEXT CHECK (status IS NULL OR status IN ('open', 'held', 'closed_sold', 'closed_lost')),
    sale_price_minor INTEGER CHECK (sale_price_minor IS NULL OR sale_price_minor >= 0),
    cost_type TEXT CHECK (cost_type IS NULL OR cost_type IN ('repair', 'upgrade', 'risk_reserve', 'other')),
    amount_minor INTEGER CHECK (amount_minor IS NULL OR amount_minor >= 0),
    note TEXT
);

INSERT INTO deal_events (deal_id, event_type, occurred_at, status, sale_price_minor, note)
SELECT id, 'baseline', updated_at, status, sale_price_minor,
       'Deal existed before append-only event history was enabled'
FROM deals;

CREATE INDEX idx_deal_events_deal_time ON deal_events(deal_id, occurred_at, id);

COMMIT;
