"""Which e-mail addresses may sign up: valid format, company domain only, no throwaway mailboxes."""

from pathlib import Path

from email_validator import EmailNotValidError, validate_email

from app.config import get_settings

_DISPOSABLE = {
    line.strip().lower()
    for line in (Path(__file__).parent / "disposable_domains.txt").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.startswith("#")
}


class EmailRejected(ValueError):
    pass


def normalize_email(address: str) -> str:
    return address.strip().lower()


def check_signup_email(address: str, allowed_domains: set[str] | None = None) -> str:
    """Return the cleaned address, or raise EmailRejected with a message the user can act on."""
    s = get_settings()
    allowed = s.allowed_domains if allowed_domains is None else allowed_domains
    address = normalize_email(address)
    if len(address) > 254:
        raise EmailRejected("That e-mail address is too long.")
    try:
        # test_environment allows the made-up .test domain outside production
        result = validate_email(address, check_deliverability=s.email_check_mx and s.is_production,
                                test_environment=not s.is_production)
    except EmailNotValidError:
        raise EmailRejected("That is not a valid e-mail address.") from None
    domain = result.domain.lower()
    if domain in _DISPOSABLE or any(domain.endswith("." + d) for d in _DISPOSABLE):
        raise EmailRejected("Throwaway e-mail addresses are not allowed.")
    if allowed and domain not in allowed:
        raise EmailRejected(f"Use your company e-mail address ({', '.join('@' + d for d in sorted(allowed))}).")
    return result.normalized.lower()
