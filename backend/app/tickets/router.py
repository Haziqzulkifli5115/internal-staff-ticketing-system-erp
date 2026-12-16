"""Ticket endpoints: /tickets/..."""

import hashlib
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from psycopg import errors
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.audit import audit
from app.auth.deps import CurrentUser, client_of, current_user, require_role
from app.db import system_db, user_db
from app.documents import service as documents
from app import jobs
from app.security.rate_limit import enforce
from app.tickets import service

router = APIRouter(prefix="/tickets", tags=["Tickets"])
staff_roles = require_role("dept_rep", "dept_head")


def _clean(value: str) -> str:
    value = value.replace("\x00", "").strip()
    if not value:
        raise ValueError("Cannot be empty.")
    return value


class TicketIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str = Field(min_length=3, max_length=200, examples=["When do the M10 bolts arrive?"])
    question: str = Field(min_length=5, max_length=5000,
                          examples=["Work order for FG-EB-110 starts soon. When does the PO for RM-FST-M10B arrive?"])
    department_hint: str | None = Field(default=None, pattern=r"^[A-Z]{2,5}$",
                                        description="Optional: the department you think should answer")

    @field_validator("subject", "question")
    @classmethod
    def not_blank(cls, value: str) -> str:
        return _clean(value)


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=10000)
    internal: bool = Field(False, description="Note for department staff only (reps and heads)")
    resolve: bool = Field(False, description="Department staff: this reply resolves the ticket")

    @field_validator("body")
    @classmethod
    def not_blank(cls, value: str) -> str:
        return _clean(value)


class TicketChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_code: str | None = Field(default=None, pattern=r"^[A-Z]{2,5}$")
    priority: Literal["low", "medium", "high", "critical"] | None = None
    status: Literal["in_progress", "waiting_on_requester", "resolved", "closed"] | None = None
    assign_to_email: str | None = Field(default=None, max_length=254)


class SourceOut(BaseModel):
    kind: str
    document_id: UUID | None
    document_title: str | None
    erp_doctype: str | None
    erp_name: str | None
    snippet: str | None


class MessageOut(BaseModel):
    id: UUID
    author_type: str
    author_name: str | None
    body: str
    is_internal: bool
    created_at: str
    sources: list[SourceOut]


class TicketOut(BaseModel):
    id: UUID
    ticket_no: str
    requester_id: UUID
    subject: str
    question: str
    status: str
    priority: str | None
    category: str | None
    department_code: str | None
    department_name: str | None
    requester_name: str
    requester_department: str
    assigned_to_name: str | None
    ai_confidence: float | None
    answer_accepted: bool | None
    sla_due_at: str | None
    escalation_level: int
    created_at: str
    updated_at: str


class TicketDetailOut(TicketOut):
    messages: list[MessageOut]


TICKET_SQL = """
    SELECT t.id, t.ticket_no, t.subject, t.question, t.status::text AS status, t.priority::text AS priority,
           t.category, d.code AS department_code, d.name AS department_name, r.full_name AS requester_name,
           rd.code AS requester_department, a.full_name AS assigned_to_name, t.ai_confidence::float AS ai_confidence,
           t.answer_accepted, t.sla_due_at::text AS sla_due_at, t.escalation_level, t.created_at::text AS created_at,
           t.updated_at::text AS updated_at, t.requester_id, t.department_id, t.assigned_to
    FROM tickets t
    LEFT JOIN departments d ON d.id = t.department_id
    JOIN users r ON r.id = t.requester_id
    JOIN departments rd ON rd.id = r.department_id
    LEFT JOIN users a ON a.id = t.assigned_to"""


def _ticket(conn, ticket_id: UUID) -> dict:
    row = conn.execute(TICKET_SQL + " WHERE t.id = %s", (ticket_id,)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found.")
    return row


def _is_department_staff(user: CurrentUser, ticket: dict) -> bool:
    return ticket["assigned_to"] == user.id or (
        user.role in ("dept_rep", "dept_head") and ticket["department_id"] == user.department_id)


@router.post("", response_model=TicketOut, status_code=status.HTTP_201_CREATED,
             summary="Ask a question; the AI answers or passes it to the right department")
def open_ticket(body: TicketIn, request: Request, background: BackgroundTasks, user: CurrentUser = Depends(current_user)):
    enforce(f"ticket:user:{user.id}", limit=20, window_seconds=3600)
    ticket_id = uuid4()
    jobs.reserve("ticket", ticket_id)
    with user_db(user.id) as conn:
        conn.execute("INSERT INTO tickets (id, requester_id, subject, question) VALUES (%s, %s, %s, %s)",
                     (ticket_id, user.id, " ".join(body.subject.split()), body.question))
        conn.execute("INSERT INTO ticket_events (ticket_id, actor_id, event_type, data) VALUES (%s, %s, 'created', %s)",
                     (ticket_id, user.id, Jsonb({"department_hint": body.department_hint} if body.department_hint else {})))
        row = _ticket(conn, ticket_id)
    jobs.ticket_created(background, ticket_id, body.department_hint)   # the AI works after the reply
    return row


@router.get("", response_model=list[TicketOut], summary="Tickets you may see")
def list_tickets(scope: Literal["mine", "assigned", "department", "all"] = "all",
                 status_filter: str | None = Query(None, alias="status", pattern=r"^[a-z_]{3,30}$"),
                 limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=100000),
                 user: CurrentUser = Depends(current_user)):
    where, params = [], []
    if scope == "mine":
        where.append("t.requester_id = %s")
        params.append(user.id)
    elif scope == "assigned":
        where.append("t.assigned_to = %s")
        params.append(user.id)
    elif scope == "department":
        where.append("t.department_id = %s")
        params.append(user.department_id)
    if status_filter:
        where.append("t.status::text = %s")
        params.append(status_filter)
    sql = TICKET_SQL + (" WHERE " + " AND ".join(where) if where else "") + \
        " ORDER BY t.created_at DESC LIMIT %s OFFSET %s"
    with user_db(user.id) as conn:   # row-level security limits this to tickets you may see
        return conn.execute(sql, (*params, limit, offset)).fetchall()


@router.get("/{ticket_id}", response_model=TicketDetailOut)
def get_ticket(ticket_id: UUID, user: CurrentUser = Depends(current_user)):
    with user_db(user.id) as conn:
        ticket = _ticket(conn, ticket_id)
        messages = conn.execute(
            """SELECT m.id, m.author_type::text AS author_type, u.full_name AS author_name, m.body, m.is_internal,
                      m.created_at::text AS created_at
               FROM ticket_messages m LEFT JOIN users u ON u.id = m.author_id
               WHERE m.ticket_id = %s ORDER BY m.created_at""", (ticket_id,)).fetchall()
        sources = conn.execute(
            """SELECT s.message_id, s.kind::text AS kind, s.document_id, s.document_title, s.erp_doctype, s.erp_name,
                      s.snippet FROM ticket_sources s JOIN ticket_messages m ON m.id = s.message_id
               WHERE m.ticket_id = %s ORDER BY s.id""", (ticket_id,)).fetchall()
    for m in messages:
        m["sources"] = [s for s in sources if s["message_id"] == m["id"]]
    return {**ticket, "messages": messages}


@router.post("/{ticket_id}/messages", response_model=TicketDetailOut, summary="Reply on a ticket")
def add_message(ticket_id: UUID, body: MessageIn, request: Request, background: BackgroundTasks,
                user: CurrentUser = Depends(current_user)):
    enforce(f"message:user:{user.id}", limit=60, window_seconds=3600)
    notify_department_why = None
    with user_db(user.id) as conn:
        ticket = _ticket(conn, ticket_id)
        staff = _is_department_staff(user, ticket)
        requester = ticket["requester_id"] == user.id
        if not (staff or requester):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the requester and the department can reply.")
        if body.internal and not staff:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only department staff can write internal notes.")
        if ticket["status"] == "closed":
            raise HTTPException(status.HTTP_409_CONFLICT, "This ticket is closed. Open a new one.")
        conn.execute("""INSERT INTO ticket_messages (ticket_id, author_type, author_id, body, is_internal)
                        VALUES (%s, %s, %s, %s, %s)""",
                     (ticket_id, "staff" if staff else "requester", user.id, body.body, body.internal))
        if staff and not body.internal:
            new_status = "resolved" if body.resolve else "waiting_on_requester"
            conn.execute("""UPDATE tickets SET status = %s, first_response_at = coalesce(first_response_at, now()),
                                assigned_to = coalesce(assigned_to, %s),
                                resolved_at = CASE WHEN %s = 'resolved' THEN now() ELSE resolved_at END
                            WHERE id = %s""", (new_status, user.id, new_status, ticket_id))
            service.notify_requester(conn, ticket_id, f"{user.full_name} ({user.department_name}) replied:\n\n{body.body}")
        elif requester and not staff and ticket["status"] in ("ai_answered", "resolved", "waiting_on_requester"):
            # A follow-up from the requester puts the ticket back in front of people
            conn.execute("UPDATE tickets SET status = 'escalated' WHERE id = %s", (ticket_id,))
            notify_department_why = f"{user.full_name} added a follow-up:\n\n{body.body}"
        conn.execute("INSERT INTO ticket_events (ticket_id, actor_id, event_type, data) VALUES (%s, %s, 'message', %s)",
                     (ticket_id, user.id, Jsonb({"internal": body.internal})))
    if notify_department_why:
        service.notify_department(ticket_id, notify_department_why)
    jobs.emails_queued(background)
    return get_ticket(ticket_id, user)


@router.post("/{ticket_id}/accept", response_model=TicketOut, summary="Requester: the answer solved it")
def accept(ticket_id: UUID, user: CurrentUser = Depends(current_user)):
    with user_db(user.id) as conn:
        ticket = _ticket(conn, ticket_id)
        if ticket["requester_id"] != user.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person who asked can accept the answer.")
        if ticket["status"] not in ("ai_answered", "waiting_on_requester", "resolved"):
            raise HTTPException(status.HTTP_409_CONFLICT, "There is no answer to accept yet.")
        conn.execute("""UPDATE tickets SET status = 'resolved', answer_accepted = true,
                        resolved_at = coalesce(resolved_at, now()) WHERE id = %s""", (ticket_id,))
        conn.execute("INSERT INTO ticket_events (ticket_id, actor_id, event_type) VALUES (%s, %s, 'answer_accepted')",
                     (ticket_id, user.id))
        return _ticket(conn, ticket_id)


class EscalateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field("The answer did not solve my problem.", min_length=3, max_length=1000)


@router.post("/{ticket_id}/escalate", response_model=TicketOut, summary="Requester: I want a person to answer")
def ask_for_person(ticket_id: UUID, body: EscalateIn, background: BackgroundTasks,
                   user: CurrentUser = Depends(current_user)):
    with user_db(user.id) as conn:
        ticket = _ticket(conn, ticket_id)
        if ticket["requester_id"] != user.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person who asked can do this.")
        if ticket["status"] not in ("ai_answered", "resolved", "waiting_on_requester"):
            raise HTTPException(status.HTTP_409_CONFLICT, f"The ticket is {ticket['status']}; a person already has it.")
        conn.execute("UPDATE tickets SET status = 'escalated', answer_accepted = false WHERE id = %s", (ticket_id,))
        conn.execute("""INSERT INTO ticket_messages (ticket_id, author_type, author_id, body)
                        VALUES (%s, 'requester', %s, %s)""", (ticket_id, user.id, f"I asked for a person: {body.reason}"))
        conn.execute("INSERT INTO ticket_events (ticket_id, actor_id, event_type) VALUES (%s, %s, 'requester_escalated')",
                     (ticket_id, user.id))
    service.notify_department(ticket_id, f"{user.full_name} asked for a person to answer: {body.reason}")
    jobs.emails_queued(background)
    with user_db(user.id) as conn:
        return _ticket(conn, ticket_id)


@router.patch("/{ticket_id}", response_model=TicketOut,
              summary="Department staff: re-route, change priority or status, assign")
def change_ticket(ticket_id: UUID, change: TicketChange, request: Request, background: BackgroundTasks,
                  user: CurrentUser = Depends(staff_roles)):
    rerouted = False
    try:
        with user_db(user.id) as conn:
            ticket = _ticket(conn, ticket_id)
            if not _is_department_staff(user, ticket):
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Only staff of the ticket's department.")
            # Record the change first: after a re-route this department can no longer see (or log on) the ticket
            conn.execute("INSERT INTO ticket_events (ticket_id, actor_id, event_type, data) VALUES (%s, %s, 'changed', %s)",
                         (ticket_id, user.id, Jsonb(change.model_dump(exclude_none=True))))
            new_department = None
            if change.department_code:
                dept = conn.execute("SELECT id FROM departments WHERE code = %s AND handles_tickets",
                                    (change.department_code,)).fetchone()
                if dept is None:
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown department.")
                if dept["id"] != ticket["department_id"]:
                    new_department = dept["id"]
                    rerouted = True
            if change.priority:
                conn.execute("UPDATE tickets SET priority = %s WHERE id = %s", (change.priority, ticket_id))
            if change.status and not rerouted:
                conn.execute("""UPDATE tickets SET status = %s,
                                resolved_at = CASE WHEN %s IN ('resolved', 'closed') THEN coalesce(resolved_at, now()) END,
                                closed_at = CASE WHEN %s = 'closed' THEN now() END WHERE id = %s""",
                             (change.status, change.status, change.status, ticket_id))
            if change.assign_to_email:
                person = conn.execute("""SELECT id FROM users WHERE email = %s AND is_active AND department_id = %s
                                         AND role IN ('dept_rep', 'dept_head')""",
                                      (change.assign_to_email.strip().lower(), ticket["department_id"])).fetchone()
                if person is None:
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                        "Assign only to a rep or head of the ticket's department.")
                conn.execute("UPDATE tickets SET assigned_to = %s WHERE id = %s", (person["id"], ticket_id))
            audit(conn, "ticket.changed", actor_id=user.id, actor_role=user.role, target_type="ticket",
                  target_id=ticket_id, ip=client_of(request).ip, details=change.model_dump(exclude_none=True))
    except errors.InsufficientPrivilege:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot make that change.") from None
    if rerouted:
        # Done as the system, after the checks above: the database would (rightly) refuse to let this
        # department move a ticket to where it can no longer see it.
        with system_db() as conn:
            conn.execute("""UPDATE tickets SET department_id = %s, assigned_to = NULL, status = 'escalated'
                            WHERE id = %s AND department_id = %s""",
                         (new_department, ticket_id, ticket["department_id"]))
        service.notify_department(ticket_id, f"{user.full_name} ({user.department_name}) sent this ticket to your department.")
    jobs.emails_queued(background)
    with system_db() as conn:   # after re-routing the old department may no longer see it
        return _ticket(conn, ticket_id)


@router.post("/{ticket_id}/messages/{message_id}/save-as-knowledge", status_code=status.HTTP_201_CREATED,
             summary="Department staff: turn a reply into a document for the AI (needs the head's approval)")
def save_as_knowledge(ticket_id: UUID, message_id: UUID, background: BackgroundTasks,
                      user: CurrentUser = Depends(staff_roles)):
    with user_db(user.id) as conn:
        ticket = _ticket(conn, ticket_id)
        if ticket["department_id"] != user.department_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only for your department's tickets.")
        msg = conn.execute("SELECT body FROM ticket_messages WHERE id = %s AND ticket_id = %s AND author_type = 'staff' "
                           "AND NOT is_internal", (message_id, ticket_id)).fetchone()
        if msg is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Reply not found.")
        text = f"# {ticket['subject']}\n\nQuestion:\n{ticket['question']}\n\nAnswer from {user.department_name}:\n{msg['body']}\n"
        data = text.encode("utf-8")
        doc_id = uuid4()
        jobs.reserve("document", doc_id)
        documents.stored_file(doc_id).parent.mkdir(parents=True, exist_ok=True)
        documents.stored_file(doc_id).write_bytes(data)
        try:
            conn.execute(
                """INSERT INTO documents (id, department_id, title, sensitivity, status, source, file_name,
                       file_size_bytes, sha256, storage_path, uploaded_by)
                   VALUES (%s, %s, %s, 'department', 'pending_approval', 'ticket_answer', %s, %s, %s, %s, %s)""",
                (doc_id, user.department_id, f"Q&A {ticket['ticket_no']}: {ticket['subject']}"[:200],
                 f"{ticket['ticket_no']}.md", len(data), hashlib.sha256(data).hexdigest(),
                 documents.stored_file(doc_id).name, user.id))
        except errors.UniqueViolation:
            documents.stored_file(doc_id).unlink(missing_ok=True)
            raise HTTPException(status.HTTP_409_CONFLICT, "This answer is already saved.") from None
    jobs.document_saved(background, doc_id)
    return {"document_id": doc_id, "message": "Saved. The department head approves it before the AI uses it."}
