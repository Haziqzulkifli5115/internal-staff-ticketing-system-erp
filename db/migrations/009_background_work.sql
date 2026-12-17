CREATE TABLE work_claims (
    kind        text NOT NULL CHECK (kind IN ('ticket', 'document')),
    target_id   uuid NOT NULL,
    attempts    smallint NOT NULL DEFAULT 1,
    claimed_at  timestamptz NOT NULL DEFAULT now(),
    claimed_by  text CHECK (length(claimed_by) <= 120),
    last_error  text CHECK (length(last_error) <= 1000),
    PRIMARY KEY (kind, target_id)
);

ALTER TABLE work_claims ENABLE ROW LEVEL SECURITY;
CREATE POLICY work_claims_system ON work_claims FOR ALL USING (app_is_system()) WITH CHECK (app_is_system());

CREATE INDEX tickets_waiting_for_ai ON tickets (created_at) WHERE status = 'new';
CREATE INDEX documents_waiting ON documents (created_at) WHERE processing_state IN ('pending', 'processing');
