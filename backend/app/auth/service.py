"""Account logic: sign-up, e-mail verification, login, sessions, password reset.

Everything here runs as 'system' (no user is logged in yet), inside one transaction per call:
either all of it happens (user + token + e-mail in the outbox) or none of it does.
"""

from dataclasses import dataclass
from uuid import UUID

from fastapi import status

from app.audit import audit, clean_ip
from app.auth import emails
from app.config import get_settings
from app.db import system_db
from app.mailer import queue_email
from app.security.email_rules import EmailRejected, check_signup_email, normalize_email
from app.security.passwords import hash_password, needs_rehash, password_problems, verify_password
from app.security.tokens import create_access_token, hash_token, new_secret_token

LOGIN_FAILED = "E-mail or password is incorrect, or the account is locked. Try again later or reset your password."
LINK_INVALID = "This link is invalid or has expired. Ask for a new one."
CHECK_INBOX = "If this e-mail can be used, a message is on its way. Check your inbox."


class AuthError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass
class Client:
    ip: str | None
    user_agent: str | None


@dataclass
class Session:
    access_token: str
    expires_in: int
    refresh_token: str
    user: dict


USER_FIELDS = """u.id, u.email::text AS email, u.full_name, u.role::text AS role, u.password_hash,
                 u.is_active, u.email_verified_at, u.failed_login_count,
                 coalesce(u.locked_until > now(), false) AS is_locked,
                 d.code AS department_code, d.name AS department_name"""


def public_user(row: dict) -> dict:
    return {k: row[k] for k in ("id", "email", "full_name", "role", "department_code", "department_name")}


def _issue_token(conn, user_id: UUID, purpose: str, hours: int) -> str:
    # Only the newest link of each kind works
    conn.execute("UPDATE auth_tokens SET used_at = now() WHERE user_id = %s AND purpose = %s AND used_at IS NULL",
                 (user_id, purpose))
    token = new_secret_token()
    conn.execute("""INSERT INTO auth_tokens (user_id, purpose, token_hash, expires_at)
                    VALUES (%s, %s, %s, now() + make_interval(hours => %s))""",
                 (user_id, purpose, hash_token(token), hours))
    return token


def _use_token(conn, token: str, purpose: str) -> dict:
    row = conn.execute(
        f"""SELECT t.id AS token_id, {USER_FIELDS} FROM auth_tokens t
            JOIN users u ON u.id = t.user_id JOIN departments d ON d.id = u.department_id
            WHERE t.token_hash = %s AND t.purpose = %s AND t.used_at IS NULL AND t.expires_at > now()
            FOR UPDATE OF t""", (hash_token(token), purpose)).fetchone()
    if row is None:
        raise AuthError(status.HTTP_400_BAD_REQUEST, LINK_INVALID)
    conn.execute("UPDATE auth_tokens SET used_at = now() WHERE id = %s", (row["token_id"],))
    return row


def _start_session(conn, user: dict, client: Client) -> Session:
    s = get_settings()
    refresh = new_secret_token()
    session_id = conn.execute(
        """INSERT INTO user_sessions (user_id, refresh_token_hash, user_agent, ip_address, expires_at)
           VALUES (%s, %s, left(%s, 400), %s, now() + make_interval(days => %s)) RETURNING id""",
        (user["id"], hash_token(refresh), client.user_agent, _ip(client), s.refresh_token_days)).fetchone()["id"]
    access, expires_in = create_access_token(user["id"], session_id)
    return Session(access, expires_in, refresh, public_user(user))


def _ip(client: Client) -> str | None:
    return clean_ip(client.ip)


# ---------------------------------------------------------------- sign-up and verification

def list_departments() -> list[dict]:
    with system_db() as conn:
        return conn.execute("SELECT code, name FROM departments ORDER BY name").fetchall()


def register(email: str, full_name: str, password: str, department_code: str, client: Client) -> None:
    """Same answer whether or not the e-mail already has an account, so nobody can probe for accounts."""
    try:
        email = check_signup_email(email)
    except EmailRejected as error:
        raise AuthError(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    problems = password_problems(password, email, full_name)
    if problems:
        raise AuthError(status.HTTP_422_UNPROCESSABLE_CONTENT, " ".join(problems))

    with system_db() as conn:
        dept = conn.execute("SELECT id FROM departments WHERE code = %s", (department_code,)).fetchone()
        if dept is None:
            raise AuthError(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a department from the list.")
        existing = conn.execute("SELECT id, full_name FROM users WHERE email = %s", (email,)).fetchone()
        if existing:
            subject, body = emails.account_already_exists(existing["full_name"])
            queue_email(conn, "verify_email", email, subject, body)
            audit(conn, "auth.signup_existing_email", target_type="user", target_id=existing["id"], ip=client.ip)
            return
        user_id = conn.execute(
            """INSERT INTO users (email, full_name, password_hash, role, department_id)
               VALUES (%s, %s, %s, 'staff', %s) RETURNING id""",
            (email, full_name, hash_password(password), dept["id"])).fetchone()["id"]
        token = _issue_token(conn, user_id, "verify_email", hours=24)
        subject, body = emails.verify_email(full_name, token)
        queue_email(conn, "verify_email", email, subject, body)
        audit(conn, "auth.signup", actor_id=user_id, actor_role="staff", target_type="user", target_id=user_id,
              ip=client.ip, details={"department": department_code})


def resend_verification(email: str, client: Client) -> None:
    with system_db() as conn:
        user = conn.execute("SELECT id, full_name, email_verified_at FROM users WHERE email = %s AND is_active",
                            (normalize_email(email),)).fetchone()
        if user and user["email_verified_at"] is None:
            token = _issue_token(conn, user["id"], "verify_email", hours=24)
            subject, body = emails.verify_email(user["full_name"], token)
            queue_email(conn, "verify_email", normalize_email(email), subject, body)


def verify_email(token: str, client: Client) -> None:
    with system_db() as conn:
        user = _use_token(conn, token, "verify_email")
        conn.execute("UPDATE users SET email_verified_at = coalesce(email_verified_at, now()) WHERE id = %s",
                     (user["id"],))
        audit(conn, "auth.email_verified", actor_id=user["id"], actor_role=user["role"], target_type="user",
              target_id=user["id"], ip=client.ip)


# ---------------------------------------------------------------- login and sessions

def login(email: str, password: str, client: Client) -> Session:
    """Failed attempts are saved BEFORE the error is raised: raising inside the transaction would roll
    back the failure counter, the lockout and the audit entry, and brute-force protection would not work."""
    s = get_settings()
    email = normalize_email(email)
    error: AuthError | None = None
    with system_db() as conn:
        user = conn.execute(f"""SELECT {USER_FIELDS} FROM users u JOIN departments d ON d.id = u.department_id
                                WHERE u.email = %s FOR UPDATE OF u""", (email,)).fetchone()
        password_ok = verify_password(user["password_hash"] if user else None, password)

        if user is None:
            audit(conn, "auth.login_failed", ip=client.ip, details={"reason": "unknown_email"})
            error = AuthError(status.HTTP_401_UNAUTHORIZED, LOGIN_FAILED)
        elif user["is_locked"] or not user["is_active"]:
            audit(conn, "auth.login_failed", actor_id=user["id"], target_type="user", target_id=user["id"],
                  ip=client.ip, details={"reason": "locked" if user["is_locked"] else "inactive"})
            error = AuthError(status.HTTP_401_UNAUTHORIZED, LOGIN_FAILED)
        elif not password_ok:
            failures = user["failed_login_count"] + 1
            if failures >= s.login_max_failures:
                conn.execute("""UPDATE users SET failed_login_count = 0,
                                locked_until = now() + make_interval(mins => %s) WHERE id = %s""",
                             (s.lockout_minutes, user["id"]))
                subject, body = emails.account_locked(user["full_name"], s.lockout_minutes)
                queue_email(conn, "ticket_update", user["email"], subject, body)
                audit(conn, "auth.account_locked", actor_id=user["id"], target_type="user", target_id=user["id"],
                      ip=client.ip, details={"minutes": s.lockout_minutes})
            else:
                conn.execute("UPDATE users SET failed_login_count = %s WHERE id = %s", (failures, user["id"]))
                audit(conn, "auth.login_failed", actor_id=user["id"], target_type="user", target_id=user["id"],
                      ip=client.ip, details={"reason": "wrong_password", "failures": failures})
            error = AuthError(status.HTTP_401_UNAUTHORIZED, LOGIN_FAILED)
        elif user["email_verified_at"] is None:
            # The password is right, so saying this reveals nothing to an attacker
            error = AuthError(status.HTTP_403_FORBIDDEN,
                              "Confirm your e-mail address first. Check your inbox, or ask for a new link.")
        else:
            new_hash = hash_password(password) if needs_rehash(user["password_hash"]) else user["password_hash"]
            conn.execute("""UPDATE users SET failed_login_count = 0, locked_until = NULL, last_login_at = now(),
                            password_hash = %s WHERE id = %s""", (new_hash, user["id"]))
            session = _start_session(conn, user, client)
            audit(conn, "auth.login", actor_id=user["id"], actor_role=user["role"], target_type="user",
                  target_id=user["id"], ip=client.ip)
    if error:
        raise error
    return session


def refresh(refresh_token: str | None, client: Client) -> Session:
    """Swap a refresh token for a new pair. Each refresh token works once.

    If an already-used token comes back, someone may have stolen it: every session of that user is ended.
    """
    if not refresh_token:
        raise AuthError(status.HTTP_401_UNAUTHORIZED, "Please log in.")
    error: AuthError | None = None
    with system_db() as conn:
        old = conn.execute(
            """SELECT id, user_id, revoked_at, expires_at > now() AS live,
                      revoked_at > now() - interval '30 seconds' AS just_rotated
               FROM user_sessions WHERE refresh_token_hash = %s FOR UPDATE""", (hash_token(refresh_token),)).fetchone()
        user = None
        if old is not None:
            user = conn.execute(f"""SELECT {USER_FIELDS} FROM users u JOIN departments d ON d.id = u.department_id
                                    WHERE u.id = %s""", (old["user_id"],)).fetchone()
        if old is None:
            error = AuthError(status.HTTP_401_UNAUTHORIZED, "Please log in.")
        elif old["revoked_at"] is not None and old["just_rotated"]:
            # Two tabs (or React's double start-up in development) refreshed at the same moment.
            # A race, not theft: refuse this one quietly; the browser already has the new cookie.
            error = AuthError(status.HTTP_401_UNAUTHORIZED, "Please log in.")
        elif old["revoked_at"] is not None:
            conn.execute("UPDATE user_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL",
                         (old["user_id"],))
            audit(conn, "auth.refresh_token_reused", actor_id=old["user_id"], target_type="user",
                  target_id=old["user_id"], ip=client.ip, details={"action": "all sessions ended"})
            error = AuthError(status.HTTP_401_UNAUTHORIZED, "Please log in again.")
        elif not old["live"] or not user["is_active"] or user["email_verified_at"] is None:
            error = AuthError(status.HTTP_401_UNAUTHORIZED, "Please log in again.")
        else:
            conn.execute("UPDATE user_sessions SET revoked_at = now(), last_used_at = now() WHERE id = %s",
                         (old["id"],))
            session = _start_session(conn, user, client)
    if error:
        raise error
    return session


def logout(session_id: UUID, everywhere: bool, user_id: UUID, client: Client) -> None:
    with system_db() as conn:
        if everywhere:
            conn.execute("UPDATE user_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL",
                         (user_id,))
        else:
            conn.execute("UPDATE user_sessions SET revoked_at = now() WHERE id = %s AND revoked_at IS NULL",
                         (session_id,))
        audit(conn, "auth.logout_all" if everywhere else "auth.logout", actor_id=user_id, target_type="user",
              target_id=user_id, ip=client.ip)


# ---------------------------------------------------------------- password reset

def forgot_password(email: str, client: Client) -> None:
    with system_db() as conn:
        user = conn.execute("SELECT id, full_name, email::text AS email FROM users WHERE email = %s AND is_active",
                            (normalize_email(email),)).fetchone()
        if user:
            token = _issue_token(conn, user["id"], "reset_password", hours=1)
            subject, body = emails.reset_password(user["full_name"], token)
            queue_email(conn, "reset_password", user["email"], subject, body)
            audit(conn, "auth.password_reset_requested", target_type="user", target_id=user["id"], ip=client.ip)


def reset_password(token: str, new_password: str, client: Client) -> None:
    with system_db() as conn:
        user = _use_token(conn, token, "reset_password")
        problems = password_problems(new_password, user["email"], user["full_name"])
        if problems:
            raise AuthError(status.HTTP_422_UNPROCESSABLE_CONTENT, " ".join(problems))
        # A working reset link proves the mailbox, so it also confirms the e-mail and lifts a lockout
        conn.execute("""UPDATE users SET password_hash = %s, failed_login_count = 0, locked_until = NULL,
                        email_verified_at = coalesce(email_verified_at, now()) WHERE id = %s""",
                     (hash_password(new_password), user["id"]))
        conn.execute("UPDATE user_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL",
                     (user["id"],))
        subject, body = emails.password_changed(user["full_name"])
        queue_email(conn, "reset_password", user["email"], subject, body)
        audit(conn, "auth.password_reset", actor_id=user["id"], actor_role=user["role"], target_type="user",
              target_id=user["id"], ip=client.ip)
