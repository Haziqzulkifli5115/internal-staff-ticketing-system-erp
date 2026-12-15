"""Admin › ERP connection: choose this installation's ERP (or none), fill in its settings, test it.

Each ERP declares its own fields (app/erp/registry.py). Secrets never leave the server: they are stored
encrypted (app/security/secrets.py) and the page only learns whether each is set. Testing reports which
checks passed, never the ERP's raw replies, so this page cannot be used to read other systems on the
network. Every change and test is in the audit log.
"""

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from app.audit import audit
from app.auth.deps import CurrentUser, client_of, require_role
from app.db import system_db
from app.erp import registry
from app.erp.base import ALL_TOOLS
from app.security.rate_limit import enforce
from app.security.secrets import SecretKeyMissing, encrypt

router = APIRouter(prefix="/admin/erp", tags=["Admin: ERP connection"])
admin_only = require_role("admin")


class FieldOut(BaseModel):
    name: str
    label: str
    kind: str
    required: bool
    placeholder: str
    help: str
    default: str


class ProviderOut(BaseModel):
    code: str
    label: str
    status: str
    note: str
    fields: list[FieldOut]


class ConnectionOut(BaseModel):
    provider: str
    label: str
    status: str
    values: dict[str, str]
    secrets_set: dict[str, bool]
    source: str
    capabilities: list[str]
    as_of: str | None
    last_test_at: datetime | None
    last_test_ok: bool | None
    last_test_detail: str | None


class ConnectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(pattern=r"^[a-z0-9_]{2,30}$")
    values: dict[str, str | bool | int | float] = Field(default_factory=dict, max_length=30)
    secrets: dict[str, str] = Field(default_factory=dict, max_length=10)   # only those being changed


class Check(BaseModel):
    name: str
    ok: bool
    detail: str
    warn: bool = False


class TestOut(BaseModel):
    ok: bool
    checks: list[Check]


def _out(cfg: registry.ConnectionSettings) -> ConnectionOut:
    spec = registry.BY_CODE.get(cfg.provider, {"label": cfg.provider, "status": "built", "fields": []})
    caps, as_of = [], None
    try:
        adapter = registry.build_adapter(cfg)
        caps = sorted(adapter.capabilities, key=ALL_TOOLS.index)
        as_of = adapter.as_of
    except Exception:  # noqa: BLE001 - incomplete settings: shown, not fatal
        pass
    secret_names = [f["name"] for f in spec["fields"] if f["kind"] == "secret"]
    return ConnectionOut(provider=cfg.provider, label=spec["label"], status=spec["status"], values=cfg.values,
                         secrets_set={n: bool(cfg.secrets.get(n)) for n in secret_names}, source=cfg.source,
                         capabilities=caps, as_of=as_of, last_test_at=cfg.last_test_at,
                         last_test_ok=cfg.last_test_ok, last_test_detail=cfg.last_test_detail)


def _current() -> registry.ConnectionSettings:
    try:
        return registry.load_settings()
    except SecretKeyMissing as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None


def _merged(body: ConnectionIn) -> registry.ConnectionSettings:
    try:
        return registry.merge(body.provider, body.values, body.secrets, _current())
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


@router.get("/providers", response_model=list[ProviderOut], summary="The ERPs PartsDesk can connect to")
def providers(_: CurrentUser = Depends(admin_only)):
    return registry.PROVIDERS


@router.get("", response_model=ConnectionOut, summary="The ERP connection in use")
def get_connection(_: CurrentUser = Depends(admin_only)):
    return _out(_current())


@router.put("", response_model=ConnectionOut, summary="Choose the ERP and save its settings")
def save_connection(body: ConnectionIn, request: Request, admin: CurrentUser = Depends(admin_only)):
    cfg = _merged(body)
    try:
        sealed = encrypt(json.dumps(cfg.secrets)) if cfg.secrets else None
    except SecretKeyMissing as error:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{error}. Ask whoever runs the server to set it.") from None
    with system_db() as conn:
        conn.execute(
            """INSERT INTO erp_connection (id, provider, base_url, api_key, api_secret_enc, options, updated_by,
                                           updated_at, last_test_at, last_test_ok, last_test_detail)
               VALUES (1, %s, NULL, NULL, %s, %s, %s, now(), NULL, NULL, NULL)
               ON CONFLICT (id) DO UPDATE SET provider = EXCLUDED.provider, base_url = NULL, api_key = NULL,
                   api_secret_enc = EXCLUDED.api_secret_enc, options = EXCLUDED.options,
                   updated_by = EXCLUDED.updated_by, updated_at = now(),
                   last_test_at = NULL, last_test_ok = NULL, last_test_detail = NULL""",
            (cfg.provider, sealed, Jsonb(cfg.values), admin.id))
        audit(conn, "erp.connection_changed", actor_id=admin.id, actor_role=admin.role, target_type="erp_connection",
              target_id="1", ip=client_of(request).ip,
              details={"provider": cfg.provider, "values": cfg.values, "secrets_changed": sorted(body.secrets)})
    registry.forget_cached()
    return _out(_current())


@router.post("/test", response_model=TestOut,
             summary="Test a connection: the saved one, or the settings sent (before saving them)")
def test_connection(request: Request, body: ConnectionIn | None = None, admin: CurrentUser = Depends(admin_only)):
    enforce(f"erp-test:user:{admin.id}", limit=10, window_seconds=60)
    cfg = _merged(body) if body else _current()
    try:
        result = registry.build_adapter(cfg).test_connection()
        checks = [Check(name=c.name, ok=c.ok, detail=c.detail[:300], warn=c.warn) for c in result.checks]
        ok = result.ok
    except Exception as error:  # noqa: BLE001 - e.g. an address that is not a web server
        checks = [Check(name="Connection", ok=False, detail=f"could not connect ({type(error).__name__})")]
        ok = False
    summary = "; ".join(f"{c.name}: {'ok' if c.ok else 'failed'}" for c in checks)[:1000]
    with system_db() as conn:
        if body is None:   # only a test of the saved settings is remembered on the page
            conn.execute("UPDATE erp_connection SET last_test_at = now(), last_test_ok = %s, last_test_detail = %s "
                         "WHERE id = 1", (ok, summary))
        audit(conn, "erp.connection_tested", actor_id=admin.id, actor_role=admin.role, target_type="erp_connection",
              target_id="1", ip=client_of(request).ip,
              details={"provider": cfg.provider, "ok": ok, "unsaved": body is not None, "checks": summary})
    return TestOut(ok=ok, checks=checks)
