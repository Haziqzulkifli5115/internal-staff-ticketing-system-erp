-- 003: tickets, their conversation, the sources behind AI answers, history, and outgoing e-mail.

CREATE SEQUENCE ticket_number_seq;

CREATE TABLE tickets (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_no            text NOT NULL UNIQUE
                         DEFAULT ('TKT-' || to_char(now(), 'YYYY') || '-' || lpad(nextval('ticket_number_seq')::text, 6, '0')),
    requester_id         uuid NOT NULL REFERENCES users(id),
    department_id        uuid REFERENCES departments(id),   -- filled in by the AI triage
    subject              text NOT NULL CHECK (length(btrim(subject)) BETWEEN 3 AND 200),
    question             text NOT NULL CHECK (length(btrim(question)) BETWEEN 5 AND 5000),
    category             text CHECK (length(category) <= 60),
    priority             ticket_priority,
    status               ticket_status NOT NULL DEFAULT 'new',
    required_sensitivity sensitivity_level,                  -- how sensitive the answer's information is
    assigned_to          uuid REFERENCES users(id),
    ai_confidence        numeric(4, 3) CHECK (ai_confidence BETWEEN 0 AND 1),
    ai_reasoning         text CHECK (length(ai_reasoning) <= 4000),
    answer_accepted      boolean,
    sla_due_at           timestamptz,
    first_response_at    timestamptz,
    resolved_at          timestamptz,
    closed_at            timestamptz,
    escalation_level     smallint NOT NULL DEFAULT 0 CHECK (escalation_level BETWEEN 0 AND 3),
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX tickets_requester ON tickets (requester_id, created_at DESC);
CREATE INDEX tickets_department ON tickets (department_id, status);
CREATE INDEX tickets_assigned ON tickets (assigned_to) WHERE assigned_to IS NOT NULL;
CREATE INDEX tickets_open_by_deadline ON tickets (sla_due_at) WHERE status NOT IN ('resolved', 'closed');
CREATE TRIGGER tickets_updated_at BEFORE UPDATE ON tickets FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE ticket_messages (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id   uuid NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    author_type message_author NOT NULL,
    author_id   uuid REFERENCES users(id),
    body        text NOT NULL CHECK (length(btrim(body)) BETWEEN 1 AND 10000),
    is_internal boolean NOT NULL DEFAULT false,   -- note between department staff, hidden from the requester
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (author_type IN ('ai', 'system') OR author_id IS NOT NULL)
);
CREATE INDEX ticket_messages_ticket ON ticket_messages (ticket_id, created_at);

-- What an answer was based on: a document passage or an ERP record. Titles are copied so history stays readable.
CREATE TABLE ticket_sources (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id     uuid NOT NULL REFERENCES ticket_messages(id) ON DELETE CASCADE,
    kind           source_kind NOT NULL,
    document_id    uuid REFERENCES documents(id) ON DELETE SET NULL,
    chunk_id       bigint REFERENCES document_chunks(id) ON DELETE SET NULL,
    document_title text CHECK (length(document_title) <= 200),
    erp_doctype    text CHECK (length(erp_doctype) <= 100),
    erp_name       text CHECK (length(erp_name) <= 140),
    snippet        text CHECK (length(snippet) <= 2000),
    score          real,
    retrieved_at   timestamptz NOT NULL DEFAULT now(),
    CHECK ((kind = 'document' AND document_title IS NOT NULL)
        OR (kind = 'erp' AND erp_doctype IS NOT NULL AND erp_name IS NOT NULL))
);
CREATE INDEX ticket_sources_message ON ticket_sources (message_id);

-- Timeline: created, classified, escalated, assigned, status changed, reminder sent ...
CREATE TABLE ticket_events (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id  uuid NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    actor_id   uuid REFERENCES users(id),       -- empty when the AI or the system did it
    event_type text NOT NULL CHECK (event_type ~ '^[a-z_]{3,40}$'),
    data       jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ticket_events_ticket ON ticket_events (ticket_id, created_at);

-- Outgoing e-mail is written here first and sent by a background worker, so a mail server outage
-- never loses an escalation and never slows down a request.
CREATE TABLE email_outbox (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind       text NOT NULL CHECK (kind IN ('verify_email', 'reset_password', 'escalation', 'ticket_update', 'sla_reminder')),
    to_address citext NOT NULL CHECK (to_address ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
    subject    text NOT NULL CHECK (length(subject) <= 300),
    body_text  text NOT NULL CHECK (length(body_text) <= 50000),
    body_html  text CHECK (length(body_html) <= 200000),
    ticket_id  uuid REFERENCES tickets(id) ON DELETE SET NULL,
    status     outbox_status NOT NULL DEFAULT 'queued',
    attempts   integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    last_error text CHECK (length(last_error) <= 2000),
    send_after timestamptz NOT NULL DEFAULT now(),
    sent_at    timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX email_outbox_pending ON email_outbox (send_after) WHERE status IN ('queued', 'failed');
