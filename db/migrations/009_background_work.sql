-- 009: bookkeeping for the background worker (Step 8).
--
-- The work itself is not copied into a queue: a ticket with status 'new' IS the job "run the AI on it",
-- and a document with processing_state 'pending' IS the job "read it". The worker finds them in their own
-- tables, so nothing can get lost between "saved" and "queued".
--
-- This table only remembers which worker took which item, when, and how many tries it has had, so that
--   * two workers never work on the same item (each claim lasts a few minutes: the lease),
--   * an item whose worker crashed is picked up again once the lease runs out,
--   * an item that keeps failing stops after a few tries and goes to people instead.

CREATE TABLE work_claims (
    kind        text NOT NULL CHECK (kind IN ('ticket', 'document')),
    target_id   uuid NOT NULL,
    attempts    smallint NOT NULL DEFAULT 1,
    claimed_at  timestamptz NOT NULL DEFAULT now(),
    claimed_by  text CHECK (length(claimed_by) <= 120),
    last_error  text CHECK (length(last_error) <= 1000),
    PRIMARY KEY (kind, target_id)
);

-- Only the backend acting as the system may touch it; users never see it.
ALTER TABLE work_claims ENABLE ROW LEVEL SECURITY;
CREATE POLICY work_claims_system ON work_claims FOR ALL USING (app_is_system()) WITH CHECK (app_is_system());

-- Fast look-ups for "anything waiting?" (the worker asks every few seconds)
CREATE INDEX tickets_waiting_for_ai ON tickets (created_at) WHERE status = 'new';
CREATE INDEX documents_waiting ON documents (created_at) WHERE processing_state IN ('pending', 'processing');
