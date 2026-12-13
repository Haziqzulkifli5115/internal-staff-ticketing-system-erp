"""PartsDesk API. Step 1: only a health check that shows whether the database and Redis are reachable."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Response

from app.cache import get_redis
from app.db import close_pool, get_pool, open_pool

REQUIRED_EXTENSIONS = ["vector", "citext", "pgcrypto"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    open_pool()
    yield
    close_pool()


app = FastAPI(title="PartsDesk API", version="0.1.0", lifespan=lifespan)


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
    return {"status": "ok" if healthy else "degraded", "checks": checks}
