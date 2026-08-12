BEGIN IMMEDIATE;

ALTER TABLE deals ADD COLUMN import_key TEXT;
ALTER TABLE deals ADD COLUMN import_source TEXT;

CREATE UNIQUE INDEX idx_deals_import_key ON deals(import_key) WHERE import_key IS NOT NULL;

COMMIT;
