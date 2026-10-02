BEGIN IMMEDIATE;

CREATE TABLE personalization_shadow_predictions (
    id INTEGER PRIMARY KEY,
    deal_evaluation_id INTEGER NOT NULL REFERENCES deal_evaluations(id) ON DELETE RESTRICT,
    listing_id TEXT NOT NULL,
    artifact_id TEXT NOT NULL CHECK (
        length(artifact_id) = 64 AND artifact_id NOT GLOB '*[^0-9a-f]*'
    ),
    artifact_schema_version TEXT NOT NULL CHECK (artifact_schema_version = '1'),
    feature_schema_version TEXT NOT NULL CHECK (feature_schema_version = '1'),
    predicted_class TEXT NOT NULL CHECK (predicted_class IN ('hot', 'potential', 'ordinary', 'bad')),
    hot REAL NOT NULL CHECK (hot BETWEEN 0 AND 1),
    potential REAL NOT NULL CHECK (potential BETWEEN 0 AND 1),
    ordinary REAL NOT NULL CHECK (ordinary BETWEEN 0 AND 1),
    bad REAL NOT NULL CHECK (bad BETWEEN 0 AND 1),
    predicted_at TEXT NOT NULL,
    UNIQUE (artifact_id, deal_evaluation_id),
    CHECK (abs(hot + potential + ordinary + bad - 1.0) <= 0.000000001),
    CHECK (predicted_class = CASE
        WHEN hot >= potential AND hot >= ordinary AND hot >= bad THEN 'hot'
        WHEN potential >= ordinary AND potential >= bad THEN 'potential'
        WHEN ordinary >= bad THEN 'ordinary' ELSE 'bad' END)
);

CREATE INDEX idx_shadow_evaluation ON personalization_shadow_predictions(deal_evaluation_id);

CREATE TRIGGER shadow_matching_evaluation BEFORE INSERT ON personalization_shadow_predictions
BEGIN
    SELECT RAISE(ABORT, 'shadow prediction requires a matching eligible evaluation')
    WHERE NOT EXISTS (
        SELECT 1 FROM deal_evaluations
        WHERE id = NEW.deal_evaluation_id AND listing_id = NEW.listing_id AND eligible = 1
    );
END;

CREATE TRIGGER shadow_no_update BEFORE UPDATE ON personalization_shadow_predictions
BEGIN SELECT RAISE(ABORT, 'shadow predictions are append-only'); END;

CREATE TRIGGER shadow_no_delete BEFORE DELETE ON personalization_shadow_predictions
BEGIN SELECT RAISE(ABORT, 'shadow predictions are append-only'); END;

CREATE TRIGGER shadow_no_replace BEFORE INSERT ON personalization_shadow_predictions
WHEN EXISTS (
    SELECT 1 FROM personalization_shadow_predictions
    WHERE id = NEW.id OR (artifact_id = NEW.artifact_id AND deal_evaluation_id = NEW.deal_evaluation_id)
)
BEGIN SELECT RAISE(ABORT, 'shadow predictions are append-only'); END;

COMMIT;
