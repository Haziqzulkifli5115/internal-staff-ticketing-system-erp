import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import jobs
from app.admin.accounts import people_router
from app.admin.accounts import router as account_requests_router
from app.admin.erp import router as erp_admin_router
from app.admin.router import router as admin_router
from app.auth.router import router as auth_router
from app.auth.service import AuthError
from app.documents.router import router as documents_router
from app.tickets.router import router as tickets_router
from app.cache import get_redis
from app.config import get_settings
from app.db import close_pool, get_pool, open_pool, system_db
from app.security.middleware import BodyLimit, SecurityHeaders

log = logging.getLogger("partsdesk")

REQUIRED_EXTENSIONS = ["vector", "citext", "pgcrypto"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    open_pool()
    yield
    close_pool()


_production = get_settings().is_production
app = FastAPI(title="PartsDesk API", version="0.8.0", lifespan=lifespan,
              description="Internal staff ticketing with AI for Tekmotif Auto Components (test data).",
              docs_url=None if _production else "/docs", redoc_url=None if _production else "/redoc",
              openapi_url=None if _production else "/openapi.json")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().frontend_url] + ([] if _production else ["http://localhost:3000"]),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.add_middleware(BodyLimit)
app.add_middleware(SecurityHeaders)

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(account_requests_router)
app.include_router(people_router)
app.include_router(erp_admin_router)
app.include_router(documents_router)
app.include_router(tickets_router)


@app.exception_handler(AuthError)
def auth_error(_: Request, error: AuthError) -> JSONResponse:
    return JSONResponse({"detail": error.message}, status_code=error.status_code)


@app.exception_handler(RequestValidationError)
def bad_input(_: Request, error: RequestValidationError) -> JSONResponse:
    problems = [{"field": ".".join(str(p) for p in e.get("loc", [])[1:]) or "body", "problem": e.get("msg", "invalid")}
                for e in error.errors()]
    return JSONResponse({"detail": "Some of the input is not valid.", "problems": problems},
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)


@app.exception_handler(Exception)
def unexpected(request: Request, error: Exception) -> JSONResponse:
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Something went wrong on our side. Please try again."},
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)


def check_database() -> dict:
    try:
        with get_pool().connection(timeout=3) as conn:
            rows = conn.execute(
                "SELECT extname FROM pg_extension WHERE extname = ANY(%s)", (REQUIRED_EXTENSIONS,)
            ).fetchall()
        missing = sorted(set(REQUIRED_EXTENSIONS) - {r["extname"] for r in rows})
        if missing:
            return {"ok": False, "detail": f"missing extensions: {', '.join(missing)}"}
        return {"ok": True}
    except Exception as error:
        return {"ok": False, "detail": type(error).__name__}


def check_redis() -> dict:
    try:
        get_redis().ping()
        return {"ok": True}
    except Exception as error:
        return {"ok": False, "detail": type(error).__name__}


@app.get("/features", summary="Whether an ERP is connected (yes or no only, never which one); no login needed")
def features() -> dict:
    from app.erp.registry import from_env
    try:
        with system_db() as conn:
            row = conn.execute("SELECT provider FROM erp_connection WHERE id = 1").fetchone()
        provider = row["provider"] if row else from_env().provider
    except Exception:
        log.warning("Could not read the ERP connection for /features", exc_info=True)
        provider = "none"
    return {"erp": provider != "none"}


@app.get("/health")
def health(response: Response) -> dict:
    checks = {"database": check_database(), "redis": check_redis()}
    healthy = all(c["ok"] for c in checks.values())
    response.status_code = 200 if healthy else 503
    worker = "inline" if jobs.inline() else {True: "running", False: "not running", None: "unknown"}[jobs.worker_alive()]
    return {"status": "ok" if healthy else "degraded", "checks": checks, "worker": worker}

