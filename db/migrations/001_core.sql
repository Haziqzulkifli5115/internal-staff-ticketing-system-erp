-- 001: types, departments, users, login sessions, extra access grants, SLA rules.

CREATE TYPE user_role AS ENUM ('staff', 'engineer', 'dept_rep', 'dept_head', 'management', 'admin');
-- Order matters: later values are more sensitive (used in >= comparisons).
CREATE TYPE sensitivity_level AS ENUM ('general', 'department', 'confidential', 'restricted');
CREATE TYPE ticket_priority AS ENUM ('low', 'medium', 'high', 'critical');
CREATE TYPE ticket_status AS ENUM ('new', 'ai_answered', 'escalated', 'in_progress', 'waiting_on_requester', 'resolved', 'closed');
CREATE TYPE document_status AS ENUM ('draft', 'pending_approval', 'approved', 'rejected', 'archived');
-- Where a document comes from: uploaded here (Scenario B), an approved ticket answer, or a connector (Scenario A).
CREATE TYPE document_source AS ENUM ('upload', 'ticket_answer', 'sharepoint', 'google_drive');
CREATE TYPE token_purpose AS ENUM ('verify_email', 'reset_password');
CREATE TYPE message_author AS ENUM ('requester', 'staff', 'ai', 'system');
CREATE TYPE source_kind AS ENUM ('document', 'erp');
CREATE TYPE outbox_status AS ENUM ('queued', 'sending', 'sent', 'failed');

CREATE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

CREATE TABLE departments (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code            text NOT NULL UNIQUE CHECK (code ~ '^[A-Z]{2,5}$'),
    name            text NOT NULL UNIQUE CHECK (length(btrim(name)) BETWEEN 2 AND 80),
    -- Shared mailbox; escalations go to the department's reps, this is the fallback
    email           citext CHECK (email IS NULL OR email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
    handles_tickets boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email              citext NOT NULL UNIQUE
                       CHECK (length(email) <= 254 AND email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
    full_name          text NOT NULL CHECK (length(btrim(full_name)) BETWEEN 2 AND 100),
    password_hash      text,              -- empty for single sign-on users (Scenario A)
    sso_subject        text UNIQUE,       -- id from the company's identity provider (Scenario A)
    role               user_role NOT NULL DEFAULT 'staff',
    department_id      uuid NOT NULL REFERENCES departments(id),
    is_active          boolean NOT NULL DEFAULT true,
    email_verified_at  timestamptz,
    failed_login_count integer NOT NULL DEFAULT 0 CHECK (failed_login_count >= 0),
    locked_until       timestamptz,
    last_login_at      timestamptz,
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX users_department_role ON users (department_id, role);
CREATE TRIGGER users_updated_at BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- One-time links for e-mail verification and password reset. Only a hash of the token is stored.
CREATE TABLE auth_tokens (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose     token_purpose NOT NULL,
    token_hash  text NOT NULL UNIQUE,
    expires_at  timestamptz NOT NULL,
    used_at     timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX auth_tokens_user ON auth_tokens (user_id, purpose);

-- Logged-in sessions (refresh tokens). Only a hash is stored; revoking a row logs that device out.
CREATE TABLE user_sessions (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    refresh_token_hash text NOT NULL UNIQUE,
    user_agent         text CHECK (length(user_agent) <= 400),
    ip_address         inet,
    created_at         timestamptz NOT NULL DEFAULT now(),
    last_used_at       timestamptz,
    expires_at         timestamptz NOT NULL,
    revoked_at         timestamptz
);
CREATE INDEX user_sessions_user ON user_sessions (user_id);

-- Extra access for a project, e.g. an engineer allowed to see Procurement's confidential cost sheets.
-- Always has an end date; restricted documents can never be opened this way.
CREATE TABLE access_grants (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    department_id   uuid NOT NULL REFERENCES departments(id),
    max_sensitivity sensitivity_level NOT NULL CHECK (max_sensitivity IN ('department', 'confidential')),
    reason          text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
    granted_by      uuid NOT NULL REFERENCES users(id),
    expires_at      timestamptz NOT NULL,
    revoked_at      timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (expires_at > created_at)
);
CREATE INDEX access_grants_user ON access_grants (user_id, department_id);

-- How fast each priority must get a first response and be resolved.
CREATE TABLE sla_policies (
    priority             ticket_priority PRIMARY KEY,
    first_response_hours integer NOT NULL CHECK (first_response_hours > 0),
    resolve_hours        integer NOT NULL,
    CHECK (resolve_hours >= first_response_hours)
);
INSERT INTO sla_policies (priority, first_response_hours, resolve_hours) VALUES
    ('critical', 2, 8),
    ('high', 4, 24),
    ('medium', 8, 72),
    ('low', 24, 120);
