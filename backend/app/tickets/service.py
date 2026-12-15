"""Ticket helpers used by the API and the background checks: notifications and response deadlines."""

import logging
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.db import system_db
from app.mailer import queue_email

log = logging.getLogger(__name__)


def department_people(conn: Connection, department: UUID | str, roles=("dept_rep",)) -> list[dict]:
    """Active reps of a department (given by id or code); falls back to its head."""
    people = conn.execute(
        """SELECT u.email::text AS email, u.full_name FROM users u JOIN departments d ON d.id = u.department_id
           WHERE (d.id::text = %s OR d.code = %s) AND u.role::text = ANY(%s)
             AND u.is_active AND u.email_verified_at IS NOT NULL""",
        (str(department), str(department), list(roles))).fetchall()
    if not people and "dept_head" not in roles:
        return department_people(conn, department, ("dept_head",))
    return people


def notify_department(ticket_id: UUID, why: str) -> None:
    """Send a ticket to its department's reps (or head), and start the response clock."""
    with system_db() as conn:
        t = conn.execute(
            """UPDATE tickets t SET sla_due_at = now() + make_interval(hours => (
                   SELECT first_response_hours FROM sla_policies WHERE priority = coalesce(t.priority, 'medium')))
               WHERE id = %s
               RETURNING ticket_no, subject, question, department_id, coalesce(priority::text, 'medium') AS priority,
                         to_char(sla_due_at AT TIME ZONE %s, 'DD Mon YYYY, HH24:MI') AS due""",
            (ticket_id, get_settings().company_timezone)).fetchone()
        if t is None or t["department_id"] is None:
            return
        for person in department_people(conn, t["department_id"]):
            queue_email(conn, "escalation", person["email"], f"[{t['priority'].upper()}] {t['ticket_no']}: {t['subject'][:150]}",
                        f"Hi {person['full_name']},\n\n{why}\n\nTicket {t['ticket_no']}, reply by {t['due']}.\n\n"
                        f"Question:\n{t['question']}\n\nOpen it: {get_settings().frontend_url}/tickets/{ticket_id}",
                        ticket_id)
        conn.execute("INSERT INTO ticket_events (ticket_id, event_type, data) VALUES (%s, 'department_notified', %s)",
                     (ticket_id, Jsonb({"why": why})))


def notify_requester(conn: Connection, ticket_id: UUID, text: str) -> None:
    t = conn.execute("""SELECT t.ticket_no, t.subject, u.email::text AS email, u.full_name FROM tickets t
                        JOIN users u ON u.id = t.requester_id WHERE t.id = %s""", (ticket_id,)).fetchone()
    if t:
        queue_email(conn, "ticket_update", t["email"], f"Update on {t['ticket_no']}: {t['subject'][:150]}",
                    f"Hi {t['full_name']},\n\n{text}\n\nOpen it: {get_settings().frontend_url}/tickets/{ticket_id}",
                    ticket_id)


def check_overdue() -> int:
    """Tickets past their response deadline climb one level: department head, then management.

    Run every minute by the worker (scripts/worker.py), or by hand: scripts/check_sla.py.
    """
    count = 0
    with system_db() as conn:
        rows = conn.execute(
            """SELECT t.id, t.ticket_no, t.subject, t.department_id, t.escalation_level, d.name AS department,
                      coalesce(t.priority::text, 'medium') AS priority
               FROM tickets t JOIN departments d ON d.id = t.department_id
               WHERE t.status IN ('escalated', 'in_progress') AND t.sla_due_at < now() AND t.escalation_level < 3
               ORDER BY t.sla_due_at FOR UPDATE OF t SKIP LOCKED""").fetchall()
        for t in rows:
            level = t["escalation_level"] + 1
            if level == 1:
                people = department_people(conn, t["department_id"], ("dept_head",))
            else:
                people = conn.execute("""SELECT email::text AS email, full_name FROM users
                                         WHERE role = 'management' AND is_active""").fetchall()
            conn.execute(
                """UPDATE tickets SET escalation_level = %s, sla_due_at = now() + make_interval(hours => (
                       SELECT first_response_hours FROM sla_policies WHERE priority = %s)) WHERE id = %s""",
                (level, t["priority"], t["id"]))
            for person in people:
                queue_email(conn, "sla_reminder", person["email"], f"OVERDUE {t['ticket_no']}: {t['subject'][:150]}",
                            f"Hi {person['full_name']},\n\nTicket {t['ticket_no']} ({t['priority']}) for {t['department']} "
                            f"has passed its response deadline (reminder level {level}).\n\n"
                            f"Open it: {get_settings().frontend_url}/tickets/{t['id']}", t["id"])
            conn.execute("INSERT INTO ticket_events (ticket_id, event_type, data) VALUES (%s, 'sla_breached', %s)",
                         (t["id"], Jsonb({"level": level})))
            count += 1
    return count
