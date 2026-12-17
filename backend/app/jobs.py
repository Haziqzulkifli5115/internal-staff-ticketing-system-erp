import logging
from uuid import UUID

from fastapi import BackgroundTasks

from app.cache import get_redis
from app.config import get_settings
from app.db import system_db

log = logging.getLogger(__name__)

WAKE_KEY = "pd:wake"
HEARTBEAT_KEY = "pd:worker:heartbeat"
MAX_ATTEMPTS = 3
TICKET_LEASE_SECONDS = 5 * 60
DOCUMENT_LEASE_SECONDS = 15 * 60


def inline() -> bool:
    return get_settings().jobs_mode.lower() == "inline"


def wake_worker() -> None:
    try:
        r = get_redis()
        r.lpush(WAKE_KEY, "1")
        r.ltrim(WAKE_KEY, 0, 99)
    except Exception as error:
        log.warning("Could not wake the worker (%s); it will find the work on its next look", type(error).__name__)


def reserve(kind: str, target_id: UUID) -> None:
    if inline():
        with system_db() as conn:
            conn.execute("""INSERT INTO work_claims (kind, target_id, claimed_by) VALUES (%s, %s, 'api-inline')
                            ON CONFLICT (kind, target_id) DO UPDATE SET claimed_at = now(), claimed_by = 'api-inline'""",
                         (kind, target_id))


def _inline_ticket(ticket_id: UUID, department_hint: str | None) -> None:
    from app.mailer import send_pending_quietly
    from app.tickets.agent import process_ticket
    process_ticket(ticket_id, department_hint)
    _finish("ticket", ticket_id)
    send_pending_quietly()


def _inline_document(doc_id: UUID) -> None:
    from app.documents.service import process_document
    from app.mailer import send_pending_quietly
    process_document(doc_id)
    _finish("document", doc_id)
    send_pending_quietly()


def ticket_created(background: BackgroundTasks, ticket_id: UUID, department_hint: str | None) -> None:
    if inline():
        background.add_task(_inline_ticket, ticket_id, department_hint)
    else:
        background.add_task(wake_worker)


def document_saved(background: BackgroundTasks, doc_id: UUID) -> None:
    if inline():
        background.add_task(_inline_document, doc_id)
    else:
        background.add_task(wake_worker)


def emails_queued(background: BackgroundTasks) -> None:
    from app.mailer import send_pending_quietly
    background.add_task(send_pending_quietly if inline() else wake_worker)


def retry_document(doc_id: UUID) -> None:
    with system_db() as conn:
        conn.execute("UPDATE documents SET processing_state = 'pending', processing_error = NULL "
                     "WHERE id = %s AND processing_state = 'failed'", (doc_id,))
        conn.execute("DELETE FROM work_claims WHERE kind = 'document' AND target_id = %s", (doc_id,))
    reserve("document", doc_id)


_CLAIM = """
WITH pick AS (
    SELECT x.id FROM {table} x
    WHERE {waiting} {only}
      AND NOT EXISTS (SELECT 1 FROM work_claims c WHERE c.kind = %(kind)s AND c.target_id = x.id
                      AND c.claimed_at > now() - make_interval(secs => %(lease)s))
    ORDER BY x.created_at LIMIT 1
    FOR UPDATE OF x SKIP LOCKED)
INSERT INTO work_claims AS c (kind, target_id, claimed_by)
SELECT %(kind)s, id, %(worker)s FROM pick
ON CONFLICT (kind, target_id) DO UPDATE
    SET attempts = c.attempts + 1, claimed_at = now(), claimed_by = EXCLUDED.claimed_by, last_error = NULL
    WHERE c.claimed_at <= now() - make_interval(secs => %(lease)s)
RETURNING target_id, attempts
"""


def claim(kind: str, worker: str, only: UUID | None = None) -> tuple[UUID, int] | None:
    only_sql = "AND x.id = %(only)s" if only else ""
    if kind == "ticket":
        sql = _CLAIM.format(table="tickets", waiting="x.status = 'new'", only=only_sql)
        lease = TICKET_LEASE_SECONDS
    else:
        sql = _CLAIM.format(table="documents", waiting="x.processing_state IN ('pending', 'processing')", only=only_sql)
        lease = DOCUMENT_LEASE_SECONDS
    with system_db() as conn:
        row = conn.execute(sql, {"kind": kind, "lease": lease, "worker": worker[:120], "only": only}).fetchone()
    return (row["target_id"], row["attempts"]) if row else None


def _finish(kind: str, target_id: UUID, error: str | None = None) -> None:
    with system_db() as conn:
        if error is None:
            conn.execute("DELETE FROM work_claims WHERE kind = %s AND target_id = %s", (kind, target_id))
        else:
            conn.execute("UPDATE work_claims SET last_error = %s WHERE kind = %s AND target_id = %s",
                         (error[:1000], kind, target_id))


def _department_hint(ticket_id: UUID) -> str | None:
    with system_db() as conn:
        row = conn.execute("""SELECT data->>'department_hint' AS hint FROM ticket_events
                              WHERE ticket_id = %s AND event_type = 'created' LIMIT 1""", (ticket_id,)).fetchone()
    return row["hint"] if row else None


def run_ticket(worker: str, only: UUID | None = None) -> bool:
    from app.tickets.agent import _last_resort, process_ticket
    claimed = claim("ticket", worker, only)
    if claimed is None:
        return False
    ticket_id, attempts = claimed
    hint = _department_hint(ticket_id)
    if attempts > MAX_ATTEMPTS:
        log.error("Ticket %s failed %s times; handing it to people without the AI", ticket_id, MAX_ATTEMPTS)
        _last_resort(ticket_id, hint)
        _finish("ticket", ticket_id)
        return True
    try:
        process_ticket(ticket_id, hint)
        _finish("ticket", ticket_id)
    except Exception as error:
        log.exception("Ticket %s: try %s failed", ticket_id, attempts)
        _finish("ticket", ticket_id, type(error).__name__)
    return True


def run_document(worker: str, only: UUID | None = None) -> bool:
    from app.documents.service import _fail, process_document
    claimed = claim("document", worker, only)
    if claimed is None:
        return False
    doc_id, attempts = claimed
    with system_db() as conn:
        conn.execute("UPDATE documents SET processing_state = 'pending' WHERE id = %s AND processing_state = 'processing'",
                     (doc_id,))
    if attempts > MAX_ATTEMPTS:
        _fail(doc_id, f"Could not be read after {MAX_ATTEMPTS} tries. Check the file, then use 'Try again'.")
        _finish("document", doc_id)
        return True
    try:
        process_document(doc_id)
        _finish("document", doc_id)
    except Exception as error:
        log.exception("Document %s: try %s failed", doc_id, attempts)
        _finish("document", doc_id, type(error).__name__)
    return True


def run_once(worker: str) -> int:
    from app.mailer import send_pending
    done = 0
    while run_ticket(worker) or run_document(worker):
        done += 1
    done += send_pending()
    return done


def worker_alive() -> bool | None:
    try:
        return bool(get_redis().exists(HEARTBEAT_KEY))
    except Exception:
        return None

