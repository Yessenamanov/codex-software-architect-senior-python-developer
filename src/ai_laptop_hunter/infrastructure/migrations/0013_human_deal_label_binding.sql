BEGIN IMMEDIATE;

-- Existing events keep their IDs/data and remain explicitly unbound.
ALTER TABLE listing_label_events ADD COLUMN deal_evaluation_id INTEGER
    REFERENCES deal_evaluations(id) ON DELETE RESTRICT;

CREATE TRIGGER listing_label_events_binding BEFORE INSERT ON listing_label_events
BEGIN
    SELECT RAISE(ABORT, 'new human labels require a matching deal evaluation')
    WHERE NEW.deal_evaluation_id IS NULL OR NOT EXISTS (
        SELECT 1 FROM deal_evaluations
        WHERE id = NEW.deal_evaluation_id AND listing_id = NEW.listing_id
    );
END;

CREATE TRIGGER listing_label_events_no_update BEFORE UPDATE ON listing_label_events
BEGIN SELECT RAISE(ABORT, 'human label events are append-only'); END;

CREATE TRIGGER listing_label_events_no_delete BEFORE DELETE ON listing_label_events
BEGIN SELECT RAISE(ABORT, 'human label events are append-only'); END;

-- REPLACE's implicit deletion can skip DELETE triggers when recursive_triggers is off.
CREATE TRIGGER listing_label_events_no_replace BEFORE INSERT ON listing_label_events
WHEN EXISTS (SELECT 1 FROM listing_label_events WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'human label events are append-only'); END;

-- The linked evaluation and its batch metadata must also resist REPLACE.
CREATE TRIGGER deal_evaluations_no_replace BEFORE INSERT ON deal_evaluations
WHEN EXISTS (
    SELECT 1 FROM deal_evaluations WHERE id = NEW.id
       OR (batch_id = NEW.batch_id AND listing_id = NEW.listing_id)
)
BEGIN SELECT RAISE(ABORT, 'deal evaluations are append-only'); END;

CREATE TRIGGER deal_evaluation_batches_no_replace BEFORE INSERT ON deal_evaluation_batches
WHEN EXISTS (SELECT 1 FROM deal_evaluation_batches WHERE id = NEW.id)
BEGIN SELECT RAISE(ABORT, 'deal evaluation batches are append-only'); END;

COMMIT;
