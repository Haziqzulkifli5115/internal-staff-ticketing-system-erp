ALTER TABLE users ADD COLUMN approved_at timestamptz DEFAULT now();
ALTER TABLE users ADD COLUMN approved_by uuid REFERENCES users(id) ON DELETE SET NULL;
UPDATE users SET approved_at = created_at;

CREATE TABLE account_requests (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind          text NOT NULL CHECK (kind IN ('signup', 'password_reset')),
    user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status        text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    requested_at  timestamptz NOT NULL DEFAULT now(),
    request_ip    inet,
    decided_at    timestamptz,
    decided_by    uuid REFERENCES users(id) ON DELETE SET NULL,
    reason        text CHECK (length(reason) <= 500),
    CHECK ((status = 'pending') = (decided_at IS NULL))
);
CREATE UNIQUE INDEX account_requests_one_pending ON account_requests (user_id, kind) WHERE status = 'pending';
CREATE INDEX account_requests_pending ON account_requests (requested_at) WHERE status = 'pending';

ALTER TABLE account_requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY account_requests_system ON account_requests FOR ALL USING (app_is_system()) WITH CHECK (app_is_system());

ALTER TABLE email_outbox DROP CONSTRAINT email_outbox_kind_check;
ALTER TABLE email_outbox ADD CONSTRAINT email_outbox_kind_check
    CHECK (kind IN ('verify_email', 'reset_password', 'escalation', 'ticket_update', 'sla_reminder', 'account_review'));
