"""Password hashing (Argon2id) and password rules."""

import hashlib
import logging
from pathlib import Path

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import get_settings

log = logging.getLogger(__name__)

MIN_LENGTH = 12
MAX_LENGTH = 128

_hasher = PasswordHasher()  # Argon2id with the library's recommended settings
# Checked when the e-mail does not exist, so a wrong e-mail takes as long as a wrong password
# (otherwise response time would reveal which e-mails have accounts).
_DUMMY_HASH = _hasher.hash("not-a-real-password-only-for-equal-timing")

_COMMON = {
    line.strip().lower()
    for line in (Path(__file__).parent / "common_passwords.txt").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.startswith("#")
}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        ok = _hasher.verify(stored_hash or _DUMMY_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return ok and stored_hash is not None


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


def _found_in_breaches(password: str) -> bool:
    """Have I Been Pwned, k-anonymity: only the first 5 characters of the SHA-1 hash leave the server."""
    digest = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()
    try:
        resp = httpx.get(f"https://api.pwnedpasswords.com/range/{digest[:5]}", timeout=3,
                         headers={"Add-Padding": "true"})
        resp.raise_for_status()
    except httpx.HTTPError as error:
        log.warning("Password breach check unavailable (%s); continuing without it", type(error).__name__)
        return False
    return any(line.split(":")[0] == digest[5:] and not line.endswith(":0") for line in resp.text.splitlines())


def password_problems(password: str, email: str = "", full_name: str = "") -> list[str]:
    """Everything wrong with a new password, in plain words. Empty list = acceptable."""
    problems = []
    if len(password) < MIN_LENGTH:
        problems.append(f"Use at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        problems.append(f"Use at most {MAX_LENGTH} characters.")
    if password != password.strip():
        problems.append("Do not start or end with a space.")
    if any(ord(c) < 32 or ord(c) == 127 for c in password):
        problems.append("Do not use control characters.")
    lowered = password.lower()
    if lowered in _COMMON:
        problems.append("This password is too common.")
    if len(set(password)) < 6:
        problems.append("Use more different characters.")
    personal = [email.split("@")[0].lower()] + [p.lower() for p in full_name.split()]
    if any(len(p) >= 4 and p in lowered for p in personal):
        problems.append("Do not use your name or e-mail in the password.")
    if not problems and get_settings().password_breach_check and _found_in_breaches(password):
        problems.append("This password appeared in a known data breach. Choose another one.")
    return problems
