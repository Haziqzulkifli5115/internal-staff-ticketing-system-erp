"""SQL Account adapter: eStream's SQL Accounting REST API (https://api.sql.my).

Requests are signed with AWS Signature Version 4 (region ap-southeast-1, service execute-api) using the access
key and secret key that SQL Account generates for an API user (Tools › Maintain User › More › API Secret
Key). The PC running SQL Account must be online for the API to answer. At most 50 records come per call.

SQL Account API          PartsDesk
/stockitem               Item, Price (reference cost and price, prices per unit of measure), and the
                         stock balance when the reply carries it (otherwise stock questions go to people)

SQL Account's API offers sales and purchase *invoices*, not open orders, so purchase orders, work orders,
BOMs and sales orders are not offered.
"""

import hashlib
import hmac
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from app.erp.base import READ_ONLY_HINT, ConnectionTest, ErpAdapter, ERPUnavailable, NotSupported
from app.erp.http import HttpSource, num, pick


class SigV4:
    """Adds an AWS Signature Version 4 to a request, as SQL Account's API requires."""

    def __init__(self, access_key: str, secret_key: str, region: str, service: str):
        self.access_key, self.secret_key, self.region, self.service = access_key, secret_key, region, service

    @staticmethod
    def _hmac(key: bytes, text: str) -> bytes:
        return hmac.new(key, text.encode(), hashlib.sha256).digest()

    def __call__(self, request: httpx.Request, now: datetime | None = None) -> None:
        now = now or datetime.now(UTC)
        amz_date, date = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
        url = request.url
        raw = url.raw_path.split(b"?")[0].decode() if isinstance(url.raw_path, bytes) else str(url.raw_path).split("?")[0]
        path = quote(raw or "/", safe="/~")   # the path as sent, encoded once more (non-S3 SigV4 rule)
        query = "&".join(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}"
                         for k, v in sorted(url.params.multi_items()))
        payload = hashlib.sha256(request.content or b"").hexdigest()
        host = url.netloc.decode() if isinstance(url.netloc, bytes) else str(url.netloc)
        canonical = "\n".join([request.method, path, query, f"host:{host}", f"x-amz-date:{amz_date}", "",
                               "host;x-amz-date", payload])
        scope = f"{date}/{self.region}/{self.service}/aws4_request"
        to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
        key = self._hmac(("AWS4" + self.secret_key).encode(), date)
        for part in (self.region, self.service, "aws4_request"):
            key = self._hmac(key, part)
        signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
        request.headers["x-amz-date"] = amz_date
        request.headers["Authorization"] = (f"AWS4-HMAC-SHA256 Credential={self.access_key}/{scope}, "
                                            f"SignedHeaders=host;x-amz-date, Signature={signature}")


def _rows(body) -> list[dict]:
    if isinstance(body, list):
        return [r for r in body if isinstance(r, dict)]
    if isinstance(body, dict):
        for key in ("data", "result", "items", "records"):
            inner = next((v for k, v in body.items() if k.lower() == key), None)
            if inner is not None:
                return _rows(inner)
        return [body] if pick(body, "code") else []
    return []


class SqlAccountAdapter(ErpAdapter):
    provider = "sql_account"
    label = "SQL Account"
    capabilities = frozenset({"stock", "item_prices"})

    def __init__(self, source):
        self.src = source

    def _item(self, code: str) -> dict | None:
        # "/stockitem/*?code=" returns one record with its detail lines; the plain list is the fallback
        for path in ("/stockitem/*", "/stockitem/"):
            try:
                rows = _rows(self.src.call("GET", path, params={"code": code}))
            except ERPUnavailable as error:
                if "400" in str(error) and path.endswith("*"):
                    continue
                raise
            match = [r for r in rows if str(pick(r, "code", default="")).upper() == code]
            if match:
                return match[0]
        return None

    def item(self, code):
        it = self._item(code)
        if not it:
            return None
        from app.erp.models import Item
        return Item(code, str(pick(it, "description", default=code)), str(pick(it, "uom", "baseuom", default="")))

    def stock(self, code):
        from app.erp.models import StockLine
        it = self._item(code)
        if not it:
            return []
        balance = pick(it, "balsqty", "balqty", "qty", "stockbalance")
        if balance is None:
            raise NotSupported("this SQL Account API reply carries no stock balance")
        return [StockLine("All locations", num(balance))]

    def item_prices(self, code):
        from app.erp.models import Price
        it = self._item(code) or {}
        prices = []
        if num(pick(it, "refcost")):
            prices.append(Price("Reference cost", num(pick(it, "refcost")), "MYR"))
        if num(pick(it, "refprice")):
            prices.append(Price("Reference price", num(pick(it, "refprice")), "MYR"))
        for line in pick(it, "sdsuom", default=[]) or []:
            uom = pick(line, "uom", default="")
            if num(pick(line, "refprice")) and uom:
                prices.append(Price(f"Price per {uom}", num(pick(line, "refprice")), "MYR"))
        return prices

    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        try:
            self.src.call("GET", "/stockitem/", params={"offset": "0"}, cache=False)
            result.add("Signed request and read stock items", True, "SQL Account answered")
        except ERPUnavailable as error:
            result.add("Signed request and read stock items", False,
                       f"SQL Account did not accept the keys or did not answer ({error}); the PC running SQL Account "
                       "must be online")
            return result
        result.warn("Read-only", READ_ONLY_HINT)
        return result


def from_settings(values: dict, secrets: dict) -> SqlAccountAdapter:
    signer = SigV4(values["access_key"], secrets["secret_key"], values.get("region") or "ap-southeast-1",
                   values.get("service") or "execute-api")
    return SqlAccountAdapter(HttpSource(values["base_url"], headers={"Accept": "application/json"},
                                        before_request=signer))
