"""Who is calling: checks the access token on every protected request."""

from dataclasses import dataclass
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.service import Client
from app.db import system_db
from app.security.tokens import decode_access_token

_bearer = HTTPBearer(auto_error=False, description="Paste the access_token from POST /auth/login")


@dataclass(frozen=True)
class CurrentUser:
    id: UUID
    email: str
    full_name: str
    role: str
    department_id: UUID
    department_code: str
    department_name: str
    session_id: UUID


def _unauthorized() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in.", headers={"WWW-Authenticate": "Bearer"})


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> CurrentUser:
    if creds is None:
        raise _unauthorized()
    try:
        claims = decode_access_token(creds.credentials)
        user_id, session_id = UUID(claims["sub"]), UUID(claims["sid"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise _unauthorized() from None
    # The session must still be live and the user still active: logout, password reset or an admin
    # deactivating someone takes effect immediately, not when the 15-minute token expires.
    with system_db() as conn:
        row = conn.execute(
            """SELECT u.id, u.email::text AS email, u.full_name, u.role::text AS role, u.department_id,
                      d.code AS department_code, d.name AS department_name
               FROM user_sessions s JOIN users u ON u.id = s.user_id JOIN departments d ON d.id = u.department_id
               WHERE s.id = %s AND s.user_id = %s AND s.revoked_at IS NULL AND s.expires_at > now()
                 AND u.is_active AND u.email_verified_at IS NOT NULL""", (session_id, user_id)).fetchone()
    if row is None:
        raise _unauthorized()
    return CurrentUser(session_id=session_id, **row)


def require_role(*roles: str):
    def check(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this.")
        return user
    return check


def client_of(request: Request) -> Client:
    return Client(ip=request.client.host if request.client else None,
                  user_agent=request.headers.get("user-agent"))
