"""PartsDesk API.

Run from the backend folder:  uvicorn app.main:app --reload --port 8000
API documentation:            http://localhost:8000/docs
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import jobs
from app.admin.erp import router as erp_admin_router
from app.admin.router import router as admin_router
from app.auth.router import router as auth_router
from app.auth.service import AuthError
from app.documents.router import router as documents_router
from app.tickets.router import router as tickets_router
from app.cache import get_redis
from app.config import get_settings
from app.db import close_pool, get_pool, open_pool
from app.security.middleware import BodyLimit, SecurityHeaders

log = logging.getLogger("partsdesk")

REQUIRED_EXTENSIONS = ["vector", "citext", "pgcrypto"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    open_pool()
    yield
    close_pool()


_production = get_settings().is_production   # also refuses to start on unsafe production settings
app = FastAPI(title="PartsDesk API", version="0.8.0", lifespan=lifespan,
              description="Internal staff ticketing with AI for Tekmotif Auto Components (test data).",
              # No public map of the API in production
              docs_url=None if _production else "/docs", redoc_url=None if _production else "/redoc",
              openapi_url=None if _production else "/openapi.json")

# The middleware added LAST runs FIRST: security headers on every answer, then the size limit, then CORS.
app.add_middleware(
    CORSMiddleware,
    # Only the PartsDesk web app may call the API from a browser (plus the dev server, outside production)
    allow_origins=[get_settings().frontend_url] + ([] if _production else ["http://localhost:3000"]),
    allow_credentials=True,  # the refresh cookie
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.add_middleware(BodyLimit)
app.add_middleware(SecurityHeaders)

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(erp_admin_router)
app.include_router(documents_router)
app.include_router(tickets_router)


@app.exception_handler(AuthError)
def auth_error(_: Request, error: AuthError) -> JSONResponse:
    return JSONResponse({"detail": error.message}, status_code=error.status_code)


@app.exception_handler(RequestValidationError)
def bad_input(_: Request, error: RequestValidationError) -> JSONResponse:
    """Say which field is wrong, but never echo what was sent: it could be a password or an attack string."""
    problems = [{"field": ".".join(str(p) for p in e.get("loc", [])[1:]) or "body", "problem": e.get("msg", "invalid")}
                for e in error.errors()]
    return JSONResponse({"detail": "Some of the input is not valid.", "problems": problems},
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)


@app.exception_handler(Exception)
def unexpected(request: Request, error: Exception) -> JSONResponse:
    """Log the details for us; show the user nothing that helps an attacker."""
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
        # Only the error type goes out: connection details stay in the server log.
        return {"ok": False, "detail": type(error).__name__}


def check_redis() -> dict:
    try:
        get_redis().ping()
        return {"ok": True}
    except Exception as error:
        return {"ok": False, "detail": type(error).__name__}


@app.get("/health")
def health(response: Response) -> dict:
    checks = {"database": check_database(), "redis": check_redis()}
    healthy = all(c["ok"] for c in checks.values())
    response.status_code = 200 if healthy else 503
    # The worker is reported but does not make the API unhealthy: the API itself still works without it.
    worker = "inline" if jobs.inline() else {True: "running", False: "not running", None: "unknown"}[jobs.worker_alive()]
    return {"status": "ok" if healthy else "degraded", "checks": checks, "worker": worker}
