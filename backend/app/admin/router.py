"""Admin endpoints: /admin/... (role 'admin' only). The admin manages accounts, not department content."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.audit import audit
from app.auth.deps import CurrentUser, client_of, require_role
from app.db import system_db, user_db

router = APIRouter(prefix="/admin", tags=["Admin"])
admin_only = require_role("admin")

Role = Literal["staff", "engineer", "dept_rep", "dept_head", "management", "admin"]


class AdminUserOut(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str
    department_code: str
    is_active: bool
    email_verified: bool
    locked: bool
    last_login_at: str | None


class UserChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role | None = None
    department_code: str | None = Field(default=None, pattern=r"^[A-Z]{2,5}$")
    is_active: bool | None = None


LIST_SQL = """
    SELECT u.id, u.email::text AS email, u.full_name, u.role::text AS role, d.code AS department_code,
           u.is_active, u.email_verified_at IS NOT NULL AS email_verified,
           coalesce(u.locked_until > now(), false) AS locked, u.last_login_at::text AS last_login_at
    FROM users u JOIN departments d ON d.id = u.department_id"""


@router.get("/users", response_model=list[AdminUserOut])
def list_users(search: str | None = Query(None, max_length=100), department: str | None = Query(None, max_length=5),
               role: Role | None = None, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=100000),
               admin: CurrentUser = Depends(admin_only)):
    where, params = [], []
    if search:
        where.append("(u.email ILIKE %s OR u.full_name ILIKE %s)")
        pattern = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        params += [pattern, pattern]
    if department:
        where.append("d.code = %s")
        params.append(department)
    if role:
        where.append("u.role = %s")
        params.append(role)
    sql = LIST_SQL + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY u.full_name LIMIT %s OFFSET %s"
    with system_db() as conn:
        return conn.execute(sql, (*params, limit, offset)).fetchall()


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def change_user(user_id: UUID, change: UserChange, request: Request, admin: CurrentUser = Depends(admin_only)):
    if user_id == admin.id and (change.role not in (None, "admin") or change.is_active is False):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "You cannot remove your own admin role or deactivate yourself. Ask another admin.")
    with system_db() as conn:
        before = conn.execute(LIST_SQL + " WHERE u.id = %s FOR UPDATE OF u", (user_id,)).fetchone()
        if before is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
        if change.role is not None:
            conn.execute("UPDATE users SET role = %s WHERE id = %s", (change.role, user_id))
        if change.department_code is not None:
            dept = conn.execute("SELECT id FROM departments WHERE code = %s", (change.department_code,)).fetchone()
            if dept is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown department.")
            conn.execute("UPDATE users SET department_id = %s WHERE id = %s", (dept["id"], user_id))
        if change.is_active is not None:
            conn.execute("UPDATE users SET is_active = %s WHERE id = %s", (change.is_active, user_id))
            if not change.is_active:
                conn.execute("UPDATE user_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL",
                             (user_id,))
        after = conn.execute(LIST_SQL + " WHERE u.id = %s", (user_id,)).fetchone()
        changed = {k: [before[k], after[k]] for k in ("role", "department_code", "is_active") if before[k] != after[k]}
        if changed:
            audit(conn, "admin.user_changed", actor_id=admin.id, actor_role=admin.role, target_type="user",
                  target_id=user_id, ip=client_of(request).ip, details=changed)
        return after


@router.post("/users/{user_id}/unlock", response_model=AdminUserOut)
def unlock_user(user_id: UUID, request: Request, admin: CurrentUser = Depends(admin_only)):
    with system_db() as conn:
        row = conn.execute("UPDATE users SET locked_until = NULL, failed_login_count = 0 WHERE id = %s RETURNING id",
                           (user_id,)).fetchone()
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
        audit(conn, "admin.user_unlocked", actor_id=admin.id, actor_role=admin.role, target_type="user",
              target_id=user_id, ip=client_of(request).ip)
        return conn.execute(LIST_SQL + " WHERE u.id = %s", (user_id,)).fetchone()


@router.get("/ticket-summary", summary="Ticket counts per department and status (no ticket contents)")
def ticket_summary(admin: CurrentUser = Depends(admin_only)):
    with user_db(admin.id) as conn:  # runs as the admin: row-level security decides what comes back
        return conn.execute("SELECT * FROM ticket_status_summary()").fetchall()
