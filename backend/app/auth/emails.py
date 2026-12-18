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



def waiting_for_it(name: str) -> tuple[str, str]:
    return "Your PartsDesk account is waiting for IT approval", _sign(
        f"Hi {name},\n\nThank you for confirming your e-mail address. IT now checks every new account before it "
        "can be used. You will get an e-mail as soon as yours is approved.")


def account_approved(name: str) -> tuple[str, str]:
    link = f"{get_settings().frontend_url}/login"
    return "Your PartsDesk account is approved", _sign(
        f"Hi {name},\n\nIT has approved your PartsDesk account. You can log in now:\n{link}")


def account_rejected(name: str, reason: str) -> tuple[str, str]:
    return "Your PartsDesk account was not approved", _sign(
        f"Hi {name},\n\nIT did not approve your PartsDesk account.\n\nReason: {reason}\n\n"
        "If you think this is a mistake, contact the IT department.")


def reset_requested(name: str) -> tuple[str, str]:
    return "Your password reset request is with IT", _sign(
        f"Hi {name},\n\nWe received a request to reset your PartsDesk password. For your security, IT checks "
        "every reset request first. If IT approves it, you will get a second e-mail with a reset link.\n\n"
        "If you did not ask for this, tell IT so they can decline it. Your password stays the same until then.")


def reset_rejected(name: str, reason: str) -> tuple[str, str]:
    return "Your password reset request was declined", _sign(
        f"Hi {name},\n\nIT declined the request to reset your PartsDesk password, so your password has not "
        f"changed.\n\nReason: {reason}\n\nIf you still need help, contact the IT department.")


def review_needed(reviewer: str, kind: str, name: str, email: str, department: str) -> tuple[str, str]:
    link = f"{get_settings().frontend_url}/account-requests"
    what = "a new account" if kind == "signup" else "a password reset"
    return f"Approval needed: {what} for {name}", _sign(
        f"Hi {reviewer},\n\n{name} ({email}, {department}) is asking for {what}. Please check that the request "
        f"is genuine before you approve it:\n{link}")


def invite(name: str, token: str, added_by: str) -> tuple[str, str]:
    link = f"{get_settings().frontend_url}/reset-password?token={token}&welcome=1"
    return "Your PartsDesk account is ready", _sign(
        f"Hi {name},\n\n{added_by} from IT has created a PartsDesk account for you. Choose your password here:\n"
        f"{link}\n\nThe link works once and expires in 3 days. If it expires, use Forgot password on the login page.")

