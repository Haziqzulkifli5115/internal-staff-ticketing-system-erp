import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from app.config import get_settings

ISSUER = "partsdesk"
AUDIENCE = "partsdesk-api"
ALGORITHM = "HS256"


def new_secret_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_access_token(user_id: UUID, session_id: UUID) -> tuple[str, int]:
    s = get_settings()
    now = datetime.now(UTC)
    lifetime = timedelta(minutes=s.access_token_minutes)
    payload = {"sub": str(user_id), "sid": str(session_id), "iat": now, "exp": now + lifetime,
               "iss": ISSUER, "aud": AUDIENCE, "typ": "access"}
    token = jwt.encode(payload, s.jwt_secret.get_secret_value(), algorithm=ALGORITHM)
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> dict:
    payload = jwt.decode(
        token, get_settings().jwt_secret.get_secret_value(), algorithms=[ALGORITHM],
        audience=AUDIENCE, issuer=ISSUER, options={"require": ["exp", "iat", "sub", "sid"]},
    )
    if payload.get("typ") != "access":
        raise jwt.InvalidTokenError("not an access token")
    return payload

