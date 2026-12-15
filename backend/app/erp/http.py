"""The HTTP plumbing every web-API adapter shares, so each adapter only describes its ERP.

HttpSource.call() sends one request and returns the decoded JSON, with:
  * short timeouts (3 s to connect, 10 s to answer) and one retry,
  * no following of redirects (a login page or another server is never read by mistake),
  * a Redis cache for reads, keyed per ERP address so two ERPs never share answers,
  * ERPUnavailable for every failure, so the ticket goes to people instead of hanging.

Adapters receive a source object with this `call` method. Tests give them a fake one with recorded replies
(tests/test_erp_adapters.py), so every adapter's translation is tested without a real ERP.
"""

import hashlib
import json
import logging
from typing import Any, Callable

import httpx
import redis

from app.cache import get_redis
from app.erp.base import ERPUnavailable

log = logging.getLogger(__name__)
CACHE_SECONDS = 300


class HttpSource:
    def __init__(self, base_url: str, headers: dict | None = None, verify: bool = True,
                 auth: httpx.Auth | None = None, before_request: Callable[[httpx.Request], None] | None = None):
        self.base_url = base_url.rstrip("/")
        self.cache_prefix = "erp:" + hashlib.sha256(self.base_url.encode()).hexdigest()[:12] + ":"
        self.before_request = before_request   # e.g. request signing (SQL Account)
        self.http = httpx.Client(base_url=self.base_url, headers=headers or {}, verify=verify, auth=auth,
                                 timeout=httpx.Timeout(10.0, connect=3.0), follow_redirects=False)

    def set_header(self, name: str, value: str) -> None:
        self.http.headers[name] = value

    def call(self, method: str, path: str, params: dict | None = None, json_body: Any = None,
             cache: bool = True, ok_404: bool = True) -> Any:
        """Decoded JSON, or None for a 404 when ok_404. Only reads are cached."""
        key = None
        if cache:
            key = self.cache_prefix + method + path + json.dumps([params, json_body], sort_keys=True, default=str)
            try:
                hit = get_redis().get(key)
                if hit:
                    return json.loads(hit)
            except redis.RedisError:
                pass
        last: Exception | None = None
        for _ in range(2):
            try:
                request = self.http.build_request(method, path, params=params, json=json_body)
                if self.before_request:
                    self.before_request(request)
                resp = self.http.send(request)
                if resp.status_code == 404 and ok_404:
                    return None
                resp.raise_for_status()
                body = resp.json() if resp.content else None
                if key:
                    try:
                        get_redis().setex(key, CACHE_SECONDS, json.dumps(body))
                    except (redis.RedisError, TypeError):
                        pass
                return body
            except (httpx.HTTPError, ValueError) as error:
                last = error
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (400, 401, 403):
                    break   # wrong login or a refused query does not get better by retrying
        status = getattr(getattr(last, "response", None), "status_code", None)
        log.warning("ERP request %s %s failed: %s %s", method, path, type(last).__name__, status or "")
        raise ERPUnavailable(f"HTTP {status}" if status else type(last).__name__)


def pick(row: Any, *names: str, default: Any = None) -> Any:
    """First present field among `names`, ignoring upper/lower case (ERPs differ: CODE, code, Code)."""
    if not isinstance(row, dict):
        return default
    lower = {k.lower(): v for k, v in row.items()}
    for name in names:
        value = lower.get(name.lower())
        if value not in (None, ""):
            return value
    return default


def num(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def day(value: Any) -> str | None:
    """'2026-12-20T00:00:00Z', '/Date(1766188800000)/' or '2026-12-20' -> '2026-12-20'."""
    if not value or value is False:
        return None
    text = str(value)
    if text.startswith("/Date("):   # SAP OData V2
        from datetime import UTC, datetime
        millis = int(text[6:].split(")")[0].split("+")[0].split("-")[0] or 0)
        return datetime.fromtimestamp(millis / 1000, tz=UTC).strftime("%Y-%m-%d")
    return text[:10]


def odata_quote(value: str) -> str:
    """A value inside an OData $filter: 'it''s'."""
    return "'" + value.replace("'", "''") + "'"
