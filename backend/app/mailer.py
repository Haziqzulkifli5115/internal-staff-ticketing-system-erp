"""Outgoing e-mail.

Requests only write e-mails into the email_outbox table, inside the same transaction as the change that
caused them. send_pending() then delivers them. If the mail server is down, the e-mail stays in the
outbox and is retried with growing gaps (1, 2, 4, 8 minutes), up to 5 attempts.
"""

import logging
import smtplib
from email.message import EmailMessage
from uuid import UUID

from psycopg import Connection

from app.config import get_settings
from app.db import system_db

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5


def queue_email(conn: Connection, kind: str, to: str, subject: str, body: str, ticket_id: UUID | None = None) -> None:
    conn.execute(
        "INSERT INTO email_outbox (kind, to_address, subject, body_text, ticket_id) VALUES (%s, %s, %s, %s, %s)",
        (kind, to, subject, body, ticket_id),
    )


def _smtp_send(to: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as smtp:
        if s.smtp_use_tls:
            smtp.starttls()
        if s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password.get_secret_value())
        smtp.send_message(msg)


def send_pending(max_emails: int = 50) -> int:
    """Send what is due. Safe to run from several workers at once (SKIP LOCKED)."""
    sent = 0
    for _ in range(max_emails):
        with system_db() as conn:
            row = conn.execute(
                """SELECT id, to_address, subject, body_text FROM email_outbox
                   WHERE status IN ('queued', 'failed') AND attempts < %s AND send_after <= now()
                   ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED""", (MAX_ATTEMPTS,)).fetchone()
            if row is None:
                break
            try:
                _smtp_send(row["to_address"], row["subject"], row["body_text"])
            except Exception as error:  # any SMTP or network problem: retry later
                log.warning("E-mail %s not sent: %s", row["id"], error)
                conn.execute(
                    """UPDATE email_outbox SET status = 'failed', attempts = attempts + 1, last_error = %s,
                       send_after = now() + interval '1 minute' * power(2, attempts) WHERE id = %s""",
                    (str(error)[:2000], row["id"]))
                continue
            conn.execute("UPDATE email_outbox SET status = 'sent', attempts = attempts + 1, sent_at = now() "
                         "WHERE id = %s", (row["id"],))
            sent += 1
    return sent


def send_pending_quietly() -> None:
    """For FastAPI background tasks: never raise into the request that queued the e-mail."""
    try:
        send_pending()
    except Exception:
        log.exception("Sending queued e-mails failed; they stay in the outbox for the next run")
