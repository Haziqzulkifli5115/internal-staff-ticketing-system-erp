from typing import Literal
from uuid import UUID

import redis
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.audit import audit
from app.auth.deps import CurrentUser, client_of, require_role
from app.cache import get_redis
from app.db import system_db, user_db
from app.security.passwords import verify_password
from app.security.rate_limit import hit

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
    approved: bool
    last_login_at: str | None


class UserPage(BaseModel):
    users: list[AdminUserOut]
    total: int
    limit: int
    offset: int


class DeactivateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=128)


class UserChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role | None = None
    department_code: str | None = Field(default=None, pattern=r"^[A-Z]{2,5}$")
    is_active: bool | None = None


LIST_SQL = """
    SELECT u.id, u.email::text AS email, u.full_name, u.role::text AS role, d.code AS department_code,
           u.is_active, u.email_verified_at IS NOT NULL AS email_verified,
           coalesce(u.locked_until > now(), false) AS locked, u.approved_at IS NOT NULL AS approved,
           u.last_login_at::text AS last_login_at
    FROM users u JOIN departments d ON d.id = u.department_id"""


@router.get("/users", response_model=UserPage)
def list_users(search: str | None = Query(None, max_length=100), department: str | None = Query(None, max_length=5),
               role: Role | None = None, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0, le=100000),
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
    filters = " WHERE " + " AND ".join(where) if where else ""
    with system_db() as conn:
        total = conn.execute("SELECT count(*) AS n FROM users u JOIN departments d ON d.id = u.department_id" + filters,
                             params).fetchone()["n"]
        rows = conn.execute(LIST_SQL + filters + " ORDER BY u.full_name, u.id LIMIT %s OFFSET %s",
                            (*params, limit, offset)).fetchall()
    return {"users": rows, "total": total, "limit": limit, "offset": offset}


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def change_user(user_id: UUID, change: UserChange, request: Request, admin: CurrentUser = Depends(admin_only)):
    if user_id == admin.id and (change.role not in (None, "admin") or change.is_active is False):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "You cannot remove your own admin role or deactivate yourself. Ask another admin.")
    if change.is_active is False:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Deactivating needs your password: use POST /admin/users/{id}/deactivate.")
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


WRONG_PASSWORD_LIMIT = 5
WRONG_PASSWORD_WINDOW = 15 * 60


def _wrong_passwords(admin_id: UUID) -> int:
    try:
        return int(get_redis().get(f"rl:admin-confirm:{admin_id}") or 0)
    except redis.RedisError:
        return 0


@router.post("/users/{user_id}/deactivate", response_model=AdminUserOut)
def deactivate_user(user_id: UUID, body: DeactivateIn, request: Request, admin: CurrentUser = Depends(admin_only)):
    if user_id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate yourself. Ask another admin.")
    if _wrong_passwords(admin.id) >= WRONG_PASSWORD_LIMIT:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong passwords. Wait 15 minutes and try again.",
                            headers={"Retry-After": str(WRONG_PASSWORD_WINDOW)})
    with system_db() as conn:
        stored = conn.execute("SELECT password_hash FROM users WHERE id = %s AND is_active", (admin.id,)).fetchone()
    if not verify_password(stored["password_hash"] if stored else None, body.password):
        hit(f"admin-confirm:{admin.id}", WRONG_PASSWORD_LIMIT, WRONG_PASSWORD_WINDOW)
        with system_db() as conn:
            audit(conn, "admin.password_check_failed", actor_id=admin.id, actor_role=admin.role, target_type="user",
                  target_id=user_id, ip=client_of(request).ip, details={"action": "deactivate"})
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Wrong password. The user was not deactivated.")
    with system_db() as conn:
        before = conn.execute(LIST_SQL + " WHERE u.id = %s FOR UPDATE OF u", (user_id,)).fetchone()
        if before is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
        conn.execute("UPDATE users SET is_active = false WHERE id = %s", (user_id,))
        conn.execute("UPDATE user_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL", (user_id,))
        if before["is_active"]:
            audit(conn, "admin.user_changed", actor_id=admin.id, actor_role=admin.role, target_type="user",
                  target_id=user_id, ip=client_of(request).ip,
                  details={"is_active": [True, False], "password_confirmed": True})
        return conn.execute(LIST_SQL + " WHERE u.id = %s", (user_id,)).fetchone()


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
    with user_db(admin.id) as conn:
        return conn.execute("SELECT * FROM ticket_status_summary()").fetchall()

