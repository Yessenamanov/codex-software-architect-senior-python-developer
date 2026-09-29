BEGIN IMMEDIATE;

ALTER TABLE notifications ADD COLUMN deal_evaluation_id INTEGER
    REFERENCES deal_evaluations(id) ON DELETE RESTRICT;
ALTER TABLE notifications ADD COLUMN superseded_at TEXT;

CREATE INDEX idx_notifications_deal_evaluation
    ON notifications(deal_evaluation_id, channel);

COMMIT;
