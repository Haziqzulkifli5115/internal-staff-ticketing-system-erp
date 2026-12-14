-- 005: row-level security, the database-side copy of the permission table in the proposal (Section 3).
--
-- How it works: for each request the backend opens a transaction and sets ONE value, app.user_id
-- (see backend/app/db.py). These functions look up that user's role and department in the users table,
-- so the backend cannot accidentally claim a different role. Background jobs (AI agent, e-mail worker)
-- set app.role = 'system' instead. With nothing set, every protected table looks empty.
--
-- The backend logs in as partsdesk_app, which is not the table owner and not a superuser, so these
-- policies always apply to it. Migrations run as the owner.

-- ---------------------------------------------------------------- who is asking

CREATE FUNCTION app_user_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.user_id', true), '')::uuid
$$;

CREATE FUNCTION app_is_system() RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT coalesce(current_setting('app.role', true), '') = 'system'
$$;

CREATE FUNCTION app_role() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT CASE WHEN app_is_system() THEN 'system'
                ELSE (SELECT role::text FROM users WHERE id = app_user_id() AND is_active)
           END
$$;

CREATE FUNCTION app_department_id() RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT department_id FROM users WHERE id = app_user_id() AND is_active
$$;

-- Does the current user have a live extra-access grant for that department, up to that level?
CREATE FUNCTION app_has_grant(p_department_id uuid, p_level sensitivity_level) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT EXISTS (
        SELECT 1 FROM access_grants
        WHERE user_id = app_user_id() AND department_id = p_department_id
          AND revoked_at IS NULL AND expires_at > now() AND max_sensitivity >= p_level)
$$;

-- ---------------------------------------------------------------- documents

-- One place that decides whether the current user may read a document. The AI search uses the same
-- tables, so the AI can only ever see what the person asking is allowed to see.
CREATE FUNCTION app_can_read_document(
    p_id uuid, p_department_id uuid, p_sensitivity sensitivity_level,
    p_is_technical boolean, p_status document_status, p_uploaded_by uuid
) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    r text := app_role();
    u uuid := app_user_id();
    d uuid := app_department_id();
BEGIN
    IF r = 'system' THEN RETURN true; END IF;
    IF r IS NULL OR u IS NULL THEN RETURN false; END IF;
    IF p_uploaded_by = u THEN RETURN true; END IF;

    -- Not approved yet (or archived/rejected): only the department's reps and head
    IF p_status <> 'approved' THEN
        RETURN r IN ('dept_rep', 'dept_head') AND p_department_id = d;
    END IF;

    IF p_sensitivity = 'general' THEN RETURN true; END IF;

    -- Restricted: named people only, whatever their role
    IF p_sensitivity = 'restricted' THEN
        RETURN EXISTS (SELECT 1 FROM document_allowed_users WHERE document_id = p_id AND user_id = u);
    END IF;

    -- The system admin manages accounts but does not read department content
    IF r = 'admin' THEN RETURN false; END IF;
    IF r = 'management' THEN RETURN true; END IF;

    IF p_sensitivity = 'department' THEN
        RETURN p_department_id = d
            OR (p_is_technical AND r = 'engineer')
            OR app_has_grant(p_department_id, 'department');
    END IF;

    -- Confidential: the department's reps and head, or a live project grant
    RETURN (p_department_id = d AND r IN ('dept_rep', 'dept_head'))
        OR app_has_grant(p_department_id, 'confidential');
END $$;

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;

CREATE POLICY documents_read ON documents FOR SELECT
    USING (app_can_read_document(id, department_id, sensitivity, is_technical, status, uploaded_by));

-- Reps and heads add documents for their own department; they start as draft or waiting for approval
CREATE POLICY documents_add ON documents FOR INSERT
    WITH CHECK (app_is_system() OR (
        app_role() IN ('dept_rep', 'dept_head')
        AND department_id = app_department_id()
        AND uploaded_by = app_user_id()
        AND status IN ('draft', 'pending_approval')));

-- Reps edit their department's documents; only the head can make one approved (usable by the AI)
CREATE POLICY documents_change ON documents FOR UPDATE
    USING (app_is_system() OR (
        app_role() IN ('dept_rep', 'dept_head') AND department_id = app_department_id()))
    WITH CHECK (app_is_system() OR (
        department_id = app_department_id()
        AND (status <> 'approved' OR app_role() = 'dept_head')));

CREATE POLICY documents_remove ON documents FOR DELETE USING (app_is_system());

ALTER TABLE document_allowed_users ENABLE ROW LEVEL SECURITY;

CREATE POLICY allowed_users_read ON document_allowed_users FOR SELECT
    USING (app_is_system() OR user_id = app_user_id()
        OR EXISTS (SELECT 1 FROM documents dd WHERE dd.id = document_id
                   AND dd.department_id = app_department_id() AND app_role() = 'dept_head'));

CREATE POLICY allowed_users_manage ON document_allowed_users FOR ALL
    USING (app_is_system() OR EXISTS (
        SELECT 1 FROM documents dd WHERE dd.id = document_id
        AND dd.department_id = app_department_id() AND app_role() = 'dept_head'))
    WITH CHECK (app_is_system() OR EXISTS (
        SELECT 1 FROM documents dd WHERE dd.id = document_id
        AND dd.department_id = app_department_id() AND app_role() = 'dept_head'));

-- Chunks follow their document: the subquery on documents is itself filtered by documents_read
ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY;

CREATE POLICY chunks_read ON document_chunks FOR SELECT
    USING (EXISTS (SELECT 1 FROM documents dd WHERE dd.id = document_id));

CREATE POLICY chunks_write ON document_chunks FOR ALL
    USING (app_is_system()) WITH CHECK (app_is_system());

-- ---------------------------------------------------------------- tickets

CREATE FUNCTION app_can_see_ticket(p_requester uuid, p_department_id uuid, p_assigned_to uuid) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    r text := app_role();
    u uuid := app_user_id();
BEGIN
    IF r = 'system' THEN RETURN true; END IF;
    IF r IS NULL OR u IS NULL THEN RETURN false; END IF;
    IF p_requester = u OR p_assigned_to = u THEN RETURN true; END IF;
    IF r = 'management' THEN RETURN true; END IF;
    RETURN r IN ('dept_rep', 'dept_head') AND p_department_id = app_department_id();
END $$;

ALTER TABLE tickets ENABLE ROW LEVEL SECURITY;

CREATE POLICY tickets_read ON tickets FOR SELECT
    USING (app_can_see_ticket(requester_id, department_id, assigned_to));

-- Anyone logged in opens tickets in their own name; triage fields are filled in by the system later
CREATE POLICY tickets_open ON tickets FOR INSERT
    WITH CHECK (app_is_system() OR (
        app_role() IS NOT NULL AND requester_id = app_user_id()
        AND status = 'new' AND assigned_to IS NULL AND priority IS NULL));

-- WITH CHECK (true): department staff may re-route a wrongly classified ticket to another department.
-- Which fields each person may change is checked by the tickets_guard trigger below.
CREATE POLICY tickets_change ON tickets FOR UPDATE
    USING (app_is_system() OR requester_id = app_user_id() OR assigned_to = app_user_id()
        OR (app_role() IN ('dept_rep', 'dept_head') AND department_id = app_department_id()))
    WITH CHECK (true);

CREATE POLICY tickets_remove ON tickets FOR DELETE USING (app_is_system());

-- Row-level security says WHICH tickets someone may update; this trigger says WHICH FIELDS.
-- A requester must not raise their own priority or move their ticket to another department.
CREATE FUNCTION tickets_guard_changes() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    r text := app_role();
    u uuid := app_user_id();
BEGIN
    IF r = 'system' THEN RETURN NEW; END IF;

    IF NEW.requester_id IS DISTINCT FROM OLD.requester_id
       OR NEW.question IS DISTINCT FROM OLD.question
       OR NEW.ticket_no IS DISTINCT FROM OLD.ticket_no THEN
        RAISE EXCEPTION 'The requester, question and ticket number cannot be changed'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    -- Department staff handling the ticket
    IF OLD.assigned_to = u
       OR (r IN ('dept_rep', 'dept_head') AND OLD.department_id = app_department_id()) THEN
        RETURN NEW;
    END IF;

    -- The requester: may accept the answer, ask for a person, or close the ticket. Nothing else.
    IF OLD.requester_id = u THEN
        IF (NEW.subject, NEW.department_id, NEW.category, NEW.priority, NEW.required_sensitivity,
            NEW.assigned_to, NEW.ai_confidence, NEW.ai_reasoning, NEW.sla_due_at,
            NEW.first_response_at, NEW.escalation_level)
           IS DISTINCT FROM
           (OLD.subject, OLD.department_id, OLD.category, OLD.priority, OLD.required_sensitivity,
            OLD.assigned_to, OLD.ai_confidence, OLD.ai_reasoning, OLD.sla_due_at,
            OLD.first_response_at, OLD.escalation_level) THEN
            RAISE EXCEPTION 'Requesters can only accept an answer, ask for a person, or close their ticket'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        IF NEW.status IS DISTINCT FROM OLD.status AND NEW.status NOT IN ('escalated', 'resolved', 'closed') THEN
            RAISE EXCEPTION 'Requesters cannot set a ticket to %', NEW.status
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'Not allowed to change this ticket' USING ERRCODE = 'insufficient_privilege';
END $$;

CREATE TRIGGER tickets_guard BEFORE UPDATE ON tickets FOR EACH ROW EXECUTE FUNCTION tickets_guard_changes();

-- Messages: visible with their ticket; internal notes only for department staff and management
ALTER TABLE ticket_messages ENABLE ROW LEVEL SECURITY;

CREATE POLICY messages_read ON ticket_messages FOR SELECT
    USING (EXISTS (SELECT 1 FROM tickets t WHERE t.id = ticket_id)
           AND (NOT is_internal OR app_role() IN ('system', 'dept_rep', 'dept_head', 'management')));

CREATE POLICY messages_add ON ticket_messages FOR INSERT
    WITH CHECK (app_is_system() OR (
        author_id = app_user_id()
        AND author_type IN ('requester', 'staff')
        AND EXISTS (SELECT 1 FROM tickets t WHERE t.id = ticket_id)
        AND (NOT is_internal OR app_role() IN ('dept_rep', 'dept_head'))));

CREATE POLICY messages_system_only ON ticket_messages FOR UPDATE USING (app_is_system());
CREATE POLICY messages_remove ON ticket_messages FOR DELETE USING (app_is_system());

ALTER TABLE ticket_sources ENABLE ROW LEVEL SECURITY;

CREATE POLICY sources_read ON ticket_sources FOR SELECT
    USING (EXISTS (SELECT 1 FROM ticket_messages m WHERE m.id = message_id));
CREATE POLICY sources_write ON ticket_sources FOR ALL
    USING (app_is_system()) WITH CHECK (app_is_system());

ALTER TABLE ticket_events ENABLE ROW LEVEL SECURITY;

CREATE POLICY events_read ON ticket_events FOR SELECT
    USING (EXISTS (SELECT 1 FROM tickets t WHERE t.id = ticket_id));
CREATE POLICY events_add ON ticket_events FOR INSERT
    WITH CHECK (app_is_system() OR (
        actor_id = app_user_id() AND EXISTS (SELECT 1 FROM tickets t WHERE t.id = ticket_id)));

-- The admin sees ticket numbers per department and status, never ticket contents
CREATE FUNCTION ticket_status_summary()
RETURNS TABLE (department text, status ticket_status, tickets bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT coalesce(d.name, '(not classified yet)'), t.status, count(*)
    FROM tickets t LEFT JOIN departments d ON d.id = t.department_id
    WHERE app_role() IN ('admin', 'management', 'system')
    GROUP BY 1, 2 ORDER BY 1, 2
$$;

-- ---------------------------------------------------------------- extra access grants and audit log

ALTER TABLE access_grants ENABLE ROW LEVEL SECURITY;

CREATE POLICY grants_read ON access_grants FOR SELECT
    USING (app_is_system() OR user_id = app_user_id() OR app_role() IN ('management', 'admin')
        OR (app_role() = 'dept_head' AND department_id = app_department_id()));

-- The department that owns the data (its head) or management gives access
CREATE POLICY grants_give ON access_grants FOR INSERT
    WITH CHECK (app_is_system() OR (
        granted_by = app_user_id() AND user_id <> app_user_id()
        AND (app_role() = 'management'
             OR (app_role() = 'dept_head' AND department_id = app_department_id()))));

CREATE POLICY grants_revoke ON access_grants FOR UPDATE
    USING (app_is_system() OR app_role() = 'management'
        OR (app_role() = 'dept_head' AND department_id = app_department_id()));

ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;

CREATE POLICY audit_read ON audit_log FOR SELECT
    USING (app_role() IN ('system', 'management', 'admin'));
CREATE POLICY audit_add ON audit_log FOR INSERT WITH CHECK (true);
