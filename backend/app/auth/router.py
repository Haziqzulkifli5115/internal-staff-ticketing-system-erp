"""Account endpoints: /auth/..."""

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Query, Request, Response, status

from app.auth import service
from app.auth.deps import CurrentUser, client_of, current_user
from app.auth.schemas import (DepartmentOut, EmailIn, LoginIn, MessageOut, RegisterIn, ResetPasswordIn, TokenIn,
                              TokenOut, UserOut)
from app.config import get_settings
from app.mailer import send_pending_quietly
from app.security.email_rules import normalize_email
from app.security.rate_limit import enforce

router = APIRouter(prefix="/auth", tags=["Accounts"])
REFRESH_COOKIE = "pd_refresh"


def _set_refresh_cookie(response: Response, token: str) -> None:
    s = get_settings()
    # httpOnly: page scripts cannot read it. SameSite=Strict: other sites cannot make the browser send it.
    response.set_cookie(REFRESH_COOKIE, token, httponly=True, secure=s.cookie_secure, samesite="strict",
                        max_age=s.refresh_token_days * 86400, path="/auth")


def _session_out(response: Response, session: service.Session) -> TokenOut:
    _set_refresh_cookie(response, session.refresh_token)
    return TokenOut(access_token=session.access_token, expires_in=session.expires_in, user=UserOut(**session.user))


@router.get("/departments", response_model=list[DepartmentOut], summary="Departments for the sign-up form")
def departments():
    return service.list_departments()


@router.post("/register", status_code=status.HTTP_202_ACCEPTED, response_model=MessageOut,
             summary="Create an account (company e-mail only)")
def register(body: RegisterIn, request: Request, background: BackgroundTasks):
    client = client_of(request)
    enforce(f"register:ip:{client.ip}", limit=10, window_seconds=3600)
    service.register(body.email, body.full_name, body.password, body.department_code, client)
    background.add_task(send_pending_quietly)
    return MessageOut(message=service.CHECK_INBOX)


@router.post("/resend-verification", status_code=status.HTTP_202_ACCEPTED, response_model=MessageOut)
def resend_verification(body: EmailIn, request: Request, background: BackgroundTasks):
    client = client_of(request)
    enforce(f"mail:ip:{client.ip}", limit=10, window_seconds=3600)
    enforce(f"mail:email:{normalize_email(body.email)}", limit=3, window_seconds=3600)
    service.resend_verification(body.email, client)
    background.add_task(send_pending_quietly)
    return MessageOut(message=service.CHECK_INBOX)


@router.post("/verify-email", response_model=MessageOut, summary="Confirm the e-mail with the token from the link")
def verify_email(body: TokenIn, request: Request):
    client = client_of(request)
    enforce(f"token:ip:{client.ip}", limit=30, window_seconds=900)
    service.verify_email(body.token, client)
    return MessageOut(message="E-mail confirmed. You can log in now.")


@router.get("/verify-email", response_model=MessageOut, include_in_schema=False)
def verify_email_link(request: Request, token: str = Query(min_length=20, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")):
    """The link in the e-mail lands here until the Next.js site exists (Step 7)."""
    return verify_email(TokenIn(token=token), request)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, response: Response, background: BackgroundTasks):
    client = client_of(request)
    enforce(f"login:ip:{client.ip}", limit=30, window_seconds=900)
    enforce(f"login:email:{normalize_email(body.email)}", limit=10, window_seconds=900)
    background.add_task(send_pending_quietly)  # e.g. the "account locked" e-mail
    return _session_out(response, service.login(body.email, body.password, client))


@router.post("/refresh", response_model=TokenOut, summary="New access token from the refresh cookie")
def refresh(request: Request, response: Response, pd_refresh: str | None = Cookie(default=None)):
    client = client_of(request)
    enforce(f"refresh:ip:{client.ip}", limit=60, window_seconds=900)
    return _session_out(response, service.refresh(pd_refresh, client))


@router.post("/logout", response_model=MessageOut)
def logout(request: Request, response: Response, user: CurrentUser = Depends(current_user),
           everywhere: bool = Query(False, description="Log out on all devices")):
    service.logout(user.session_id, everywhere, user.id, client_of(request))
    response.delete_cookie(REFRESH_COOKIE, path="/auth")
    return MessageOut(message="Logged out.")


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED, response_model=MessageOut)
def forgot_password(body: EmailIn, request: Request, background: BackgroundTasks):
    client = client_of(request)
    enforce(f"mail:ip:{client.ip}", limit=10, window_seconds=3600)
    enforce(f"mail:email:{normalize_email(body.email)}", limit=3, window_seconds=3600)
    service.forgot_password(body.email, client)
    background.add_task(send_pending_quietly)
    return MessageOut(message=service.CHECK_INBOX)


@router.post("/reset-password", response_model=MessageOut)
def reset_password(body: ResetPasswordIn, request: Request, background: BackgroundTasks):
    client = client_of(request)
    enforce(f"token:ip:{client.ip}", limit=30, window_seconds=900)
    service.reset_password(body.token, body.new_password, client)
    background.add_task(send_pending_quietly)
    return MessageOut(message="Password changed. Log in with your new password.")


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser = Depends(current_user)):
    return UserOut(id=user.id, email=user.email, full_name=user.full_name, role=user.role,
                   department_code=user.department_code, department_name=user.department_name)
