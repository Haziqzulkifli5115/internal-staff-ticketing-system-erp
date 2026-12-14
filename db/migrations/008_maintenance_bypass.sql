-- 008: let the owner login change tickets directly (maintenance), like row-level security already does.

CREATE OR REPLACE FUNCTION tickets_guard_changes() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    r text := app_role();
    u uuid := app_user_id();
BEGIN
    IF r = 'system' THEN RETURN NEW; END IF;
    -- The owner login (migrations, maintenance, tests) is a superuser: row-level security does not apply
    -- to it either. The backend's own login (partsdesk_app) is never a superuser, so it is still checked.
    IF (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN RETURN NEW; END IF;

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
