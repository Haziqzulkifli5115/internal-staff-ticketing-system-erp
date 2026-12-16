"""Which ERP this installation uses, the settings each ERP needs, and the adapter that talks to it.

The admin chooses the ERP in the web app (Admin › ERP connection), which saves it in the erp_connection
table (db/migrations/010). Until then the ERP_* settings in .env are used. ERP_PROVIDER=fake in .env always
wins: it is the offline test stand-in and never touches a real ERP.

Every ERP declares the fields its connection needs (PROVIDERS). Non-secret fields are stored as they are;
fields of kind "secret" (passwords, keys, tokens) are stored together, encrypted with ERP_SECRET_KEY.
"""

import importlib
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

from app.config import get_settings
from app.erp.base import ErpAdapter, ERPUnavailable, NoErp

log = logging.getLogger(__name__)
CACHE_SECONDS = 30   # a change on the admin page reaches every API and worker process within this time


def _f(name, label, kind="text", required=True, placeholder="", help="", default=""):
    return {"name": name, "label": label, "kind": kind, "required": required, "placeholder": placeholder,
            "help": help, "default": default}


# status: "tested" = checked against a real running ERP in this project; "built" = written from the vendor's
# API documentation and tested with sample replies, to be checked against the customer's system once.
PROVIDERS = [
    {"code": "none", "label": "No ERP", "status": "tested", "module": None,
     "note": "PartsDesk answers from documents only; questions that need live data go to people.", "fields": []},
    {"code": "erpnext", "label": "ERPNext", "status": "tested", "module": "app.erp.erpnext",
     "note": "REST API with the API key and secret of a read-only ERPNext user.",
     "fields": [_f("base_url", "ERPNext address", "url", placeholder="http://localhost:8090"),
                _f("api_key", "API key"),
                _f("api_secret", "API secret", "secret")]},
    {"code": "odoo", "label": "Odoo (17, 18, 19)", "status": "built", "module": "app.erp.odoo",
     "note": "Odoo's JSON-2 API (Odoo 19+) with the API key of a user in read-only groups. On Odoo's own cloud "
             "this needs a Custom plan.",
     "fields": [_f("base_url", "Odoo address", "url", placeholder="https://yourcompany.odoo.com"),
                _f("database", "Database name", required=False, help="Only needed if the server has several databases"),
                _f("api_key", "API key", "secret", help="Odoo: Preferences › Account Security › New API key"),
                _f("currency", "Currency for sales prices", required=False, default="MYR")]},
    {"code": "sap_s4hana", "label": "SAP S/4HANA", "status": "built", "module": "app.erp.sap_s4hana",
     "note": "SAP's OData APIs, with a communication user (cloud) or technical user (on-premise) that has "
             "display-only authorisations.",
     "fields": [_f("base_url", "SAP Gateway address", "url", placeholder="https://my-s4.example.com",
                   help="Without /sap/opu/odata/..."),
                _f("sap_client", "SAP client", required=False, placeholder="100"),
                _f("username", "User"),
                _f("password", "Password", "secret"),
                _f("plant", "Plant", required=False, help="Only show stock of this plant")]},
    {"code": "sap_b1", "label": "SAP Business One (incl. version for SAP HANA)", "status": "built",
     "module": "app.erp.sap_b1",
     "note": "The Service Layer, with a B1 user that has read-only authorisations.",
     "fields": [_f("base_url", "Service Layer address", "url", placeholder="https://b1server:50000"),
                _f("company_db", "Company database", placeholder="SBODEMOMY"),
                _f("username", "B1 user"),
                _f("password", "Password", "secret"),
                _f("allow_self_signed", "Server uses a self-signed certificate (office network only)",
                   "checkbox", required=False, default="false")]},
    {"code": "dynamics_bc", "label": "Microsoft Dynamics 365 Business Central", "status": "built",
     "module": "app.erp.dynamics_bc",
     "note": "Business Central API v2.0 with a Microsoft Entra app registration (client credentials) that "
             "has only a read permission set in Business Central.",
     "fields": [_f("tenant_id", "Microsoft tenant ID", placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"),
                _f("environment", "Environment", default="production"),
                _f("company_name", "Company name", help="As shown in Business Central"),
                _f("client_id", "App (client) ID"),
                _f("client_secret", "Client secret", "secret"),
                _f("currency", "Currency", required=False, default="MYR")]},
    {"code": "autocount", "label": "AutoCount (AOTG API)", "status": "built", "module": "app.erp.autocount",
     "note": "AutoCount's AOTG API. The account book must be activated with AOTG; the paths come from your AOTG "
             "API reference, and lookups whose path is left empty are switched off.",
     "fields": [_f("base_url", "AOTG API address", "url", default="https://aotgapi.autocountcloud.com"),
                _f("username", "AOTG user (e-mail)"),
                _f("password", "Password", "secret"),
                _f("book_api_key", "Account book API key", "secret", help="Given when the book was activated with AOTG"),
                _f("path_item", "Path: one stock item", placeholder="/api/public/v1/StockItem/GetStockItem/{code}",
                   help="{code} is replaced by the item code"),
                _f("path_stock", "Path: stock balance of an item", required=False),
                _f("path_purchase_orders", "Path: purchase orders of an item", required=False),
                _f("path_sales_orders", "Path: sales orders of an item", required=False)]},
    {"code": "sql_account", "label": "SQL Account (REST API)", "status": "built", "module": "app.erp.sql_account",
     "note": "SQL Account's REST API (requests signed with AWS SigV4). The access and secret keys come from "
             "Tools › Maintain User › API Secret Key; give that user view rights only.",
     "fields": [_f("base_url", "API address", "url", default="https://api.sql.my"),
                _f("access_key", "Access key"),
                _f("secret_key", "Secret key", "secret"),
                _f("region", "Signing region", required=False, default="ap-southeast-1"),
                _f("service", "Signing service", required=False, default="execute-api")]},
    {"code": "generic_rest", "label": "Other ERP (generic REST API)", "status": "built",
     "module": "app.erp.generic_rest",
     "note": "Any ERP with a JSON web API: describe where each lookup is and where its fields are "
             "(see docs/ERP_INTEGRATION.md).",
     "fields": [_f("base_url", "API address", "url", placeholder="https://erp.example.com/api"),
                _f("auth_header", "Login header name", required=False, default="Authorization"),
                _f("auth_value", "Login header value", "secret", required=False, placeholder="Bearer abc123…"),
                _f("mapping", "Mapping (JSON)", "textarea")]},
    {"code": "file_import", "label": "ERP without an API (file import)", "status": "built",
     "module": "app.erp.file_import",
     "note": "The ERP exports CSV files on a schedule into the import folder on the PartsDesk server "
             "(ERP_IMPORT_DIR, default data/erp_import). Answers say how old the data is.",
     "fields": [_f("max_age_hours", "Treat data older than this as unavailable (hours)", "number",
                   required=False, default="24")]},
]
BY_CODE = {p["code"]: p for p in PROVIDERS}
TEXT_LIMITS = {"text": 300, "url": 300, "secret": 2000, "textarea": 20000, "number": 10, "checkbox": 5}


@dataclass
class ConnectionSettings:
    provider: str
    values: dict = field(default_factory=dict)    # non-secret fields
    secrets: dict = field(default_factory=dict)   # plain text, in memory only
    source: str = "env"                           # env | database
    updated_at: datetime | None = None
    last_test_at: datetime | None = None
    last_test_ok: bool | None = None
    last_test_detail: str | None = None


def from_env() -> ConnectionSettings:
    s = get_settings()
    if s.erp_provider == "erpnext" and s.erp_api_key:
        return ConnectionSettings("erpnext", {"base_url": s.erp_url, "api_key": s.erp_api_key},
                                  {"api_secret": s.erp_api_secret.get_secret_value()})
    return ConnectionSettings("none")


def load_settings() -> ConnectionSettings:
    """The saved connection, or the .env settings if none has been saved."""
    from app.db import system_db
    from app.security.secrets import decrypt
    with system_db() as conn:
        row = conn.execute("SELECT * FROM erp_connection WHERE id = 1").fetchone()
    if row is None:
        return from_env()
    values = dict(row["options"] or {})
    secrets: dict = {}
    if row["api_secret_enc"]:
        plain = decrypt(row["api_secret_enc"])
        try:
            secrets = json.loads(plain)
        except ValueError:
            secrets = {"api_secret": plain}          # saved by the first version of this page
    if row["base_url"]:
        values.setdefault("base_url", row["base_url"])
    if row["api_key"]:
        values.setdefault("api_key", row["api_key"])
    return ConnectionSettings(provider=row["provider"], values=values, secrets=secrets, source="database",
                              updated_at=row["updated_at"], last_test_at=row["last_test_at"],
                              last_test_ok=row["last_test_ok"], last_test_detail=row["last_test_detail"])


def _check_url(label: str, value: str) -> str:
    value = value.strip().rstrip("/")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"{label} must be a web address starting with http:// or https://")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError(f"{label} must not contain a login, ? or #: use the fields for the login")
    return value


def merge(provider: str, values_in: dict, secrets_in: dict, current: ConnectionSettings) -> ConnectionSettings:
    """Check what the admin sent against the ERP's field list. Secrets not sent are kept from the saved
    connection of the same ERP. Raises ValueError with a message the admin can act on."""
    spec = BY_CODE.get(provider)
    if spec is None:
        raise ValueError("Unknown ERP.")
    fields = {f["name"]: f for f in spec["fields"]}
    unknown = (set(values_in) | set(secrets_in)) - set(fields)
    if unknown:
        raise ValueError(f"Not a setting of {spec['label']}: {', '.join(sorted(unknown))}")
    same = current.provider == provider
    values, secrets = {}, {}
    for name, f in fields.items():
        if f["kind"] == "secret":
            sent = (secrets_in.get(name) or "").strip()
            value = sent or (current.secrets.get(name, "") if same else "")
            if len(value) > TEXT_LIMITS["secret"]:
                raise ValueError(f"{f['label']} is too long")
            if value:
                secrets[name] = value
        else:
            raw = values_in.get(name, "")
            value = (str(raw).lower() if isinstance(raw, bool) else str(raw)).strip() or f["default"]
            if len(value) > TEXT_LIMITS[f["kind"]]:
                raise ValueError(f"{f['label']} is too long")
            if value and f["kind"] == "url":
                value = _check_url(f["label"], value)
            if value and f["kind"] == "number":
                try:
                    value = str(max(1, int(float(value))))
                except ValueError:
                    raise ValueError(f"{f['label']} must be a number") from None
            if f["kind"] == "checkbox":
                value = "true" if value in ("true", "1", "yes", "on") else "false"
            if value and f["kind"] == "textarea" and name == "mapping":
                try:
                    json.loads(value)
                except ValueError as error:
                    raise ValueError(f"{f['label']} is not valid JSON ({error})") from None
            if value:
                values[name] = value
        if f["required"] and not (secrets.get(name) or values.get(name)):
            raise ValueError(f"Fill in: {f['label']}")
    return ConnectionSettings(provider, values, secrets)


def _reachable(values: dict) -> dict:
    """Inside Docker, an ERP saved as http://localhost:8090 is on the host computer, not in the container."""
    alias = get_settings().localhost_alias
    url = values.get("base_url", "")
    if not alias or not url:
        return values
    parts = urlsplit(url)
    if parts.hostname in ("localhost", "127.0.0.1"):
        netloc = alias + (f":{parts.port}" if parts.port else "")
        return {**values, "base_url": parts._replace(netloc=netloc).geturl()}
    return values


def build_adapter(cfg: ConnectionSettings) -> ErpAdapter:
    spec = BY_CODE.get(cfg.provider)
    if spec is None:
        raise ValueError(f"Unknown ERP {cfg.provider!r}")
    if spec["module"] is None:
        return NoErp()
    return importlib.import_module(spec["module"]).from_settings(_reachable(cfg.values), cfg.secrets)


_lock = threading.Lock()
_cached: tuple[float, ErpAdapter] | None = None
_fake: ErpAdapter | None = None


def get_erp() -> ErpAdapter:
    """The adapter for the ERP this installation uses right now."""
    global _cached, _fake
    if get_settings().erp_provider == "fake":
        if _fake is None:
            from app.erp.erpnext import ERPNextAdapter, FakeERPNextAPI
            _fake = ERPNextAdapter(FakeERPNextAPI())
        return _fake
    with _lock:
        if _cached and time.monotonic() - _cached[0] < CACHE_SECONDS:
            return _cached[1]
        try:
            adapter = build_adapter(load_settings())
        except Exception as error:  # noqa: BLE001 - a broken setting must never break tickets
            log.error("ERP connection settings could not be used (%s); answering without the ERP", error)
            raise ERPUnavailable("ERP connection settings could not be used") from None
        _cached = (time.monotonic(), adapter)
        return adapter


def forget_cached() -> None:
    """After the admin saves new settings: this process uses them at once (others within CACHE_SECONDS)."""
    global _cached
    with _lock:
        _cached = None
