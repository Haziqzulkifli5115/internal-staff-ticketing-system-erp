"""Background work: the AI on new tickets, reading uploaded documents, e-mails, deadline checks.

Two modes (JOBS_MODE in .env):

  worker  (default) the API only saves the ticket or document and answers at once. A separate process,
          scripts/worker.py, does the slow work. A slow AI call or a 300-page PDF never holds up
          anyone's page, the API can be restarted without losing work, and you can run more workers
          when there is more to do.
  inline  the API does the work itself after replying (FastAPI background tasks), as in Steps 5-7.
          Used by the tests, and handy if you do not want to run the worker.

How the worker finds work: a ticket with status 'new' is waiting for the AI and a document with
processing_state 'pending' is waiting to be read. There is no separate queue that could get out of step
with the data. The work_claims table (db/migrations/009) stops two workers taking the same item and
gives up after MAX_ATTEMPTS. The API pushes a "wake up" note to Redis so the worker starts within a
moment instead of waiting for its next look; if Redis is down the worker still looks every few seconds.
"""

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
TICKET_LEASE_SECONDS = 5 * 60      # the AI normally needs well under a minute
DOCUMENT_LEASE_SECONDS = 15 * 60   # a large PDF needs many embedding calls


def inline() -> bool:
    return get_settings().jobs_mode.lower() == "inline"


def wake_worker() -> None:
    try:
        r = get_redis()
        r.lpush(WAKE_KEY, "1")
        r.ltrim(WAKE_KEY, 0, 99)   # a burst of uploads needs only one wake-up, not thousands
    except Exception as error:  # noqa: BLE001 - the worker also looks on its own every few seconds
        log.warning("Could not wake the worker (%s); it will find the work on its next look", type(error).__name__)


# ------------------------------------------------------------- called by the API

def reserve(kind: str, target_id: UUID) -> None:
    """Inline mode: claim the item BEFORE it is saved, so a worker that happens to be running never takes
    it as well. Worker mode: nothing to do."""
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
    """After the ticket is saved (and reserve() was called before saving it)."""
    if inline():
        background.add_task(_inline_ticket, ticket_id, department_hint)
    else:
        background.add_task(wake_worker)


def document_saved(background: BackgroundTasks, doc_id: UUID) -> None:
    """After the document is saved (and reserve() was called before saving it)."""
    if inline():
        background.add_task(_inline_document, doc_id)
    else:
        background.add_task(wake_worker)


def emails_queued(background: BackgroundTasks) -> None:
    from app.mailer import send_pending_quietly
    background.add_task(send_pending_quietly if inline() else wake_worker)


def retry_document(doc_id: UUID) -> None:
    """A failed document goes back to the waiting list with fresh attempts."""
    with system_db() as conn:
        conn.execute("UPDATE documents SET processing_state = 'pending', processing_error = NULL "
                     "WHERE id = %s AND processing_state = 'failed'", (doc_id,))
        conn.execute("DELETE FROM work_claims WHERE kind = 'document' AND target_id = %s", (doc_id,))
    reserve("document", doc_id)


# ------------------------------------------------------------- used by the worker

# Pick the oldest waiting item nobody holds, and claim it. The NOT EXISTS skips items with a fresh claim;
# the WHERE on the conflict makes it race-proof, because ON CONFLICT always sees the latest committed claim.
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
    """Claim the oldest waiting item of this kind. `only` limits it to one item (used by the tests, which
    share the database with your real data)."""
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
    """Take one waiting ticket and run the AI on it. False when there was nothing to take."""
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
        process_ticket(ticket_id, hint)    # never raises; escalates on any problem
        _finish("ticket", ticket_id)
    except Exception as error:  # noqa: BLE001 - e.g. the database went away; the lease brings it back
        log.exception("Ticket %s: try %s failed", ticket_id, attempts)
        _finish("ticket", ticket_id, type(error).__name__)
    return True


def run_document(worker: str, only: UUID | None = None) -> bool:
    from app.documents.service import _fail, process_document
    claimed = claim("document", worker, only)
    if claimed is None:
        return False
    doc_id, attempts = claimed
    with system_db() as conn:   # a worker died half-way through it: start again from the beginning
        conn.execute("UPDATE documents SET processing_state = 'pending' WHERE id = %s AND processing_state = 'processing'",
                     (doc_id,))
    if attempts > MAX_ATTEMPTS:
        _fail(doc_id, f"Could not be read after {MAX_ATTEMPTS} tries. Check the file, then use 'Try again'.")
        _finish("document", doc_id)
        return True
    try:
        process_document(doc_id)     # records its own failures on the document
        _finish("document", doc_id)
    except Exception as error:  # noqa: BLE001
        log.exception("Document %s: try %s failed", doc_id, attempts)
        _finish("document", doc_id, type(error).__name__)
    return True


def run_once(worker: str) -> int:
    """Do everything waiting right now, one item at a time. Returns how many items were handled."""
    from app.mailer import send_pending
    done = 0
    while run_ticket(worker) or run_document(worker):
        done += 1
    done += send_pending()
    return done


def worker_alive() -> bool | None:
    """True if a worker reported in during the last minute; None if Redis cannot be asked."""
    try:
        return bool(get_redis().exists(HEARTBEAT_KEY))
    except Exception:  # noqa: BLE001
        return None
