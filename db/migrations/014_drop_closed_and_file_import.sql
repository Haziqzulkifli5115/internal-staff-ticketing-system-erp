SELECT set_config('app.role', 'system', true);

UPDATE tickets SET status = 'resolved', resolved_at = coalesce(resolved_at, closed_at, now())
WHERE status = 'closed';
ALTER TABLE tickets ADD CONSTRAINT tickets_status_not_closed CHECK (status <> 'closed');
ALTER TABLE tickets DROP COLUMN closed_at;

CREATE OR REPLACE FUNCTION tickets_guard_changes() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    r text := app_role();
    u uuid := app_user_id();
BEGIN
    IF r = 'system' THEN RETURN NEW; END IF;
    IF (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN RETURN NEW; END IF;

    IF NEW.requester_id IS DISTINCT FROM OLD.requester_id
       OR NEW.question IS DISTINCT FROM OLD.question
       OR NEW.ticket_no IS DISTINCT FROM OLD.ticket_no THEN
        RAISE EXCEPTION 'The requester, question and ticket number cannot be changed'
            USING ERRCODE = 'insufficient_privilege';
    END IF;

    IF OLD.assigned_to = u
       OR (r IN ('dept_rep', 'dept_head') AND OLD.department_id = app_department_id()) THEN
        RETURN NEW;
    END IF;

    IF OLD.requester_id = u THEN
        IF (NEW.subject, NEW.department_id, NEW.category, NEW.priority, NEW.required_sensitivity,
            NEW.assigned_to, NEW.ai_confidence, NEW.ai_reasoning, NEW.sla_due_at,
            NEW.first_response_at, NEW.escalation_level)
           IS DISTINCT FROM
           (OLD.subject, OLD.department_id, OLD.category, OLD.priority, OLD.required_sensitivity,
            OLD.assigned_to, OLD.ai_confidence, OLD.ai_reasoning, OLD.sla_due_at,
            OLD.first_response_at, OLD.escalation_level) THEN
            RAISE EXCEPTION 'Requesters can only accept an answer or ask for a person'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        IF NEW.status IS DISTINCT FROM OLD.status AND NEW.status NOT IN ('escalated', 'resolved') THEN
            RAISE EXCEPTION 'Requesters cannot set a ticket to %', NEW.status
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'Not allowed to change this ticket' USING ERRCODE = 'insufficient_privilege';
END $$;

UPDATE erp_connection
SET provider = 'none', base_url = NULL, api_key = NULL, api_secret_enc = NULL, options = '{}',
    updated_at = now(), last_test_at = NULL, last_test_ok = NULL, last_test_detail = NULL
WHERE provider = 'file_import';
