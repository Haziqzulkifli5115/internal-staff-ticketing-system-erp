"""Encrypting secrets that PartsDesk has to keep, such as the ERP connection's password.

Fernet (AES-128 in CBC mode with an HMAC-SHA256 check, from the `cryptography` package): what is stored is
unreadable and cannot be changed without the key. The key is ERP_SECRET_KEY in .env, never in the
database, so a stolen database backup alone does not reveal the ERP login.

New key:  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


class SecretKeyMissing(RuntimeError):
    pass


def _fernet() -> Fernet:
    key = get_settings().erp_secret_key.get_secret_value()
    if not key:
        raise SecretKeyMissing("ERP_SECRET_KEY is not set in .env")
    try:
        return Fernet(key.encode())
    except ValueError:
        raise SecretKeyMissing("ERP_SECRET_KEY is not a valid key (see app/security/secrets.py)") from None


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise SecretKeyMissing("The stored ERP password cannot be read with this ERP_SECRET_KEY. "
                               "Enter the password again on the ERP connection page.") from None
