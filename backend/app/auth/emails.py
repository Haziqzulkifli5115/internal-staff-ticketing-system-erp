"""Text of the account e-mails."""

from app.config import get_settings

SIGNATURE = "\n\nPartsDesk, {company}\nThis is an automatic message. If you did not expect it, you can ignore it."


def _sign(body: str) -> str:
    return body + SIGNATURE.format(company=get_settings().company_name)


def verify_email(name: str, token: str) -> tuple[str, str]:
    link = f"{get_settings().frontend_url}/auth/verify-email?token={token}"
    return "Confirm your PartsDesk account", _sign(
        f"Hi {name},\n\nConfirm your e-mail address to activate your PartsDesk account:\n{link}\n\n"
        "The link works once and expires in 24 hours.")


def account_already_exists(name: str) -> tuple[str, str]:
    link = f"{get_settings().frontend_url}/forgot-password"
    return "Someone tried to sign up with your e-mail", _sign(
        f"Hi {name},\n\nSomeone tried to create a PartsDesk account with your e-mail address, but you already "
        f"have one. If it was you and you forgot your password, reset it here:\n{link}")


def reset_password(name: str, token: str) -> tuple[str, str]:
    link = f"{get_settings().frontend_url}/reset-password?token={token}"
    return "Reset your PartsDesk password", _sign(
        f"Hi {name},\n\nUse this link to choose a new password:\n{link}\n\n"
        "The link works once and expires in 1 hour. If you did not ask for this, ignore this e-mail; "
        "your password stays the same.")


def password_changed(name: str) -> tuple[str, str]:
    return "Your PartsDesk password was changed", _sign(
        f"Hi {name},\n\nYour password was just changed and all your devices were logged out. "
        "If this was not you, contact IT immediately.")


def account_locked(name: str, minutes: int) -> tuple[str, str]:
    return "Your PartsDesk account was locked", _sign(
        f"Hi {name},\n\nThere were too many wrong password attempts on your account, so it is locked for "
        f"{minutes} minutes. If this was not you, reset your password and tell IT.")
