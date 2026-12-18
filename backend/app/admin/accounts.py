from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app import jobs
from app.audit import audit
from app.auth import emails
from app.auth.deps import CurrentUser, client_of, current_user
from app.auth.schemas import NewPersonIn
from app.auth.service import REVIEWER_ROLES, _issue_token
from app.db import system_db
from app.mailer import queue_email
from app.security.email_rules import EmailRejected, check_signup_email

router = APIRouter(prefix="/account-requests", tags=["Account requests"])
people_router = APIRouter(prefix="/people", tags=["Account requests"])


def can_review(user: CurrentUser) -> bool:
    return user.role == "admin" or (user.department_code == "IT" and user.role in REVIEWER_ROLES)


def reviewer_only(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if not can_review(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only IT reps, IT heads and the system admin review accounts.")
    return user


class RequestOut(BaseModel):
    id: UUID
    kind: str
    status: str
    requested_at: str
    decided_at: str | None
    decided_by_name: str | None
    reason: str | None
    user_id: UUID
    full_name: str
    email: str
    department_name: str
    email_verified: bool


class RejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=500)


LIST_SQL = """
    SELECT r.id, r.kind, r.status, r.requested_at::text AS requested_at, r.decided_at::text AS decided_at,
           dby.full_name AS decided_by_name, r.reason, u.id AS user_id, u.full_name, u.email::text AS email,
           d.name AS department_name, u.email_verified_at IS NOT NULL AS email_verified
    FROM account_requests r
    JOIN users u ON u.id = r.user_id
    JOIN departments d ON d.id = u.department_id
    LEFT JOIN users dby ON dby.id = r.decided_by"""


@router.get("", response_model=list[RequestOut], summary="Sign-ups and password resets waiting for IT")
def list_requests(state: Literal["pending", "decided"] = "pending", limit: int = Query(100, ge=1, le=200),
                  reviewer: CurrentUser = Depends(reviewer_only)):
    where = "r.status = 'pending'" if state == "pending" else "r.status <> 'pending'"
    order = "r.requested_at" if state == "pending" else "r.decided_at DESC"
    with system_db() as conn:
        return conn.execute(f"{LIST_SQL} WHERE {where} ORDER BY {order} LIMIT %s", (limit,)).fetchall()


def _pending(conn, request_id: UUID, reviewer: CurrentUser) -> dict:
    row = conn.execute(LIST_SQL + " WHERE r.id = %s FOR UPDATE OF r", (request_id,)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found.")
    if row["status"] != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, "This request was already decided.")
    if row["user_id"] == reviewer.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot approve or decline your own request.")
    return row


@router.post("/{request_id}/approve", response_model=RequestOut)
def approve(request_id: UUID, request: Request, background: BackgroundTasks,
            reviewer: CurrentUser = Depends(reviewer_only)):
    with system_db() as conn:
        req = _pending(conn, request_id, reviewer)
        user = conn.execute("SELECT is_active, approved_at FROM users WHERE id = %s", (req["user_id"],)).fetchone()
        if req["kind"] == "signup":
            if not req["email_verified"]:
                raise HTTPException(status.HTTP_409_CONFLICT,
                                    "This person has not confirmed their e-mail address yet. Approve it after they do.")
            conn.execute("UPDATE users SET approved_at = now(), approved_by = %s WHERE id = %s",
                         (reviewer.id, req["user_id"]))
            subject, body = emails.account_approved(req["full_name"])
            queue_email(conn, "account_review", req["email"], subject, body)
        else:
            if not user["is_active"] or user["approved_at"] is None:
                raise HTTPException(status.HTTP_409_CONFLICT, "This account is not active, so it cannot be reset.")
            token = _issue_token(conn, req["user_id"], "reset_password", hours=1)
            subject, body = emails.reset_password(req["full_name"], token)
            queue_email(conn, "reset_password", req["email"], subject, body)
        conn.execute("UPDATE account_requests SET status = 'approved', decided_at = now(), decided_by = %s WHERE id = %s",
                     (reviewer.id, request_id))
        audit(conn, f"account.{req['kind']}_approved", actor_id=reviewer.id, actor_role=reviewer.role,
              target_type="user", target_id=req["user_id"], ip=client_of(request).ip)
        result = conn.execute(LIST_SQL + " WHERE r.id = %s", (request_id,)).fetchone()
    jobs.emails_queued(background)
    return result


@router.post("/{request_id}/reject", response_model=RequestOut)
def reject(request_id: UUID, body: RejectIn, request: Request, background: BackgroundTasks,
           reviewer: CurrentUser = Depends(reviewer_only)):
    reason = " ".join(body.reason.split())
    with system_db() as conn:
        req = _pending(conn, request_id, reviewer)
        if req["kind"] == "signup":
            conn.execute("UPDATE users SET is_active = false WHERE id = %s AND approved_at IS NULL", (req["user_id"],))
            subject, text = emails.account_rejected(req["full_name"], reason)
        else:
            subject, text = emails.reset_rejected(req["full_name"], reason)
        queue_email(conn, "account_review", req["email"], subject, text)
        conn.execute("""UPDATE account_requests SET status = 'rejected', decided_at = now(), decided_by = %s, reason = %s
                        WHERE id = %s""", (reviewer.id, reason, request_id))
        audit(conn, f"account.{req['kind']}_rejected", actor_id=reviewer.id, actor_role=reviewer.role,
              target_type="user", target_id=req["user_id"], ip=client_of(request).ip, details={"reason": reason})
        result = conn.execute(LIST_SQL + " WHERE r.id = %s", (request_id,)).fetchone()
    jobs.emails_queued(background)
    return result


class PersonOut(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str
    department_code: str


@people_router.post("", response_model=PersonOut, status_code=status.HTTP_201_CREATED,
                    summary="IT adds a person; they get an e-mail to choose their own password")
def add_person(body: NewPersonIn, request: Request, background: BackgroundTasks,
               reviewer: CurrentUser = Depends(reviewer_only)):
    if body.role == "admin" and reviewer.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the system admin can add another system admin.")
    try:
        email = check_signup_email(body.email)
    except EmailRejected as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    with system_db() as conn:
        dept = conn.execute("SELECT id FROM departments WHERE code = %s", (body.department_code,)).fetchone()
        if dept is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a department from the list.")
        if conn.execute("SELECT 1 FROM users WHERE email = %s", (email,)).fetchone():
            raise HTTPException(status.HTTP_409_CONFLICT, "Someone with this e-mail already has an account.")
        person = conn.execute(
            """INSERT INTO users (email, full_name, role, department_id, approved_at, approved_by)
               VALUES (%s, %s, %s, %s, now(), %s)
               RETURNING id, email::text AS email, full_name, role::text AS role""",
            (email, body.full_name, body.role, dept["id"], reviewer.id)).fetchone()
        token = _issue_token(conn, person["id"], "reset_password", hours=72)
        subject, text = emails.invite(body.full_name, token, reviewer.full_name)
        queue_email(conn, "account_review", email, subject, text)
        audit(conn, "account.person_added", actor_id=reviewer.id, actor_role=reviewer.role, target_type="user",
              target_id=person["id"], ip=client_of(request).ip,
              details={"role": body.role, "department": body.department_code})
    jobs.emails_queued(background)
    return {**person, "department_code": body.department_code}

