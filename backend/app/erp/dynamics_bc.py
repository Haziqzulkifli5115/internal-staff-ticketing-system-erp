"""Microsoft Dynamics 365 Business Central adapter: the standard API v2.0.

Login: OAuth client credentials with a Microsoft Entra app registration (tenant ID, client ID, client
secret), scope https://api.businesscentral.dynamics.com/.default. In Business Central the app is registered
under "Microsoft Entra Applications" with a read-only permission set (e.g. D365 READ).

API v2.0 entity                          PartsDesk
items                                    Item, StockLine (inventory, all locations), Price (unit cost/price)
purchaseOrders (+ purchaseOrderLines)    PurchaseOrder
salesOrders (+ salesOrderLines)          SalesOrder

The standard API has no production orders or BOMs, so work orders, BOM and part cost are not offered; a
customer's partner can publish custom API pages for them.
"""

import time

import httpx

from app.erp.base import READ_ONLY_HINT, ConnectionTest, ErpAdapter, ERPUnavailable
from app.erp.http import HttpSource, day, num, odata_quote
from app.erp.models import Item, OrderLine, Price, PurchaseOrder, SalesOrder, StockLine

API = "https://api.businesscentral.dynamics.com/v2.0"


class TokenProvider:
    """Gets and renews the Microsoft access token (valid about an hour)."""

    def __init__(self, tenant: str, client_id: str, client_secret: str):
        self.url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
        self.form = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret,
                     "scope": "https://api.businesscentral.dynamics.com/.default"}
        self.token, self.expires = "", 0.0

    def __call__(self) -> str:
        if time.time() < self.expires - 60:
            return self.token
        try:
            resp = httpx.post(self.url, data=self.form, timeout=10, follow_redirects=False)
            resp.raise_for_status()
            body = resp.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ERPUnavailable(f"Microsoft sign-in failed ({type(error).__name__})") from None
        self.token, self.expires = body["access_token"], time.time() + int(body.get("expires_in", 3600))
        return self.token


class DynamicsBCAdapter(ErpAdapter):
    provider = "dynamics_bc"
    label = "Dynamics 365 Business Central"
    capabilities = frozenset({"stock", "purchase_orders", "item_prices", "sales_orders"})

    def __init__(self, source, token, company_name: str, currency: str = "MYR"):
        self.src = source
        self.token = token
        self.company_name = company_name
        self.currency = currency
        self._company_id: str | None = None

    def _get(self, path: str, **query) -> list[dict]:
        self.src.set_header("Authorization", f"Bearer {self.token()}")
        body = self.src.call("GET", path, params={f"${k}": v for k, v in query.items()}) or {}
        return body.get("value", [body] if "id" in body else [])

    def _company(self) -> str:
        if self._company_id is None:
            rows = self._get("/companies", filter=f"name eq {odata_quote(self.company_name)}")
            if not rows:
                raise ERPUnavailable(f"company {self.company_name!r} not found")
            self._company_id = rows[0]["id"]
        return f"/companies({self._company_id})"

    def _item(self, code: str) -> dict | None:
        rows = self._get(f"{self._company()}/items", filter=f"number eq {odata_quote(code)}", top="1")
        return rows[0] if rows else None

    def item(self, code):
        it = self._item(code)
        return Item(it.get("number", code), it.get("displayName") or code, it.get("baseUnitOfMeasureCode", "")) if it else None

    def stock(self, code):
        it = self._item(code)
        return [StockLine("All locations", num(it.get("inventory")))] if it else []

    def _po(self, o: dict, only: str | None = None) -> PurchaseOrder:
        lines = [ln for ln in o.get("purchaseOrderLines", []) if ln.get("lineType", "Item") == "Item"]
        ordered = sum(num(ln.get("quantity")) for ln in lines)
        received = sum(num(ln.get("receivedQuantity")) for ln in lines)
        return PurchaseOrder(
            number=o.get("number", ""), supplier=o.get("vendorName", ""), ordered_on=day(o.get("orderDate")),
            due_on=day(o.get("requestedReceiptDate")) or min((day(ln.get("expectedReceiptDate")) for ln in lines
                                                               if ln.get("expectedReceiptDate")), default=None),
            status=str(o.get("status", "")).lower() or "open",
            received_pct=100 * received / ordered if ordered else 0,
            lines=[OrderLine(ln.get("lineObjectNumber", ""), num(ln.get("quantity")), num(ln.get("directUnitCost")),
                             num(ln.get("receivedQuantity"))) for ln in lines])

    def purchase_orders_for_item(self, code):
        orders = self._get(f"{self._company()}/purchaseOrders", filter="fullyReceived eq false",
                           expand="purchaseOrderLines", orderby="requestedReceiptDate", top="50")
        mine = [o for o in orders if any(ln.get("lineObjectNumber") == code for ln in o.get("purchaseOrderLines", []))]
        return [self._po(o) for o in mine[:5]]

    def purchase_order(self, number):
        rows = self._get(f"{self._company()}/purchaseOrders", filter=f"number eq {odata_quote(number)}",
                         expand="purchaseOrderLines", top="1")
        return self._po(rows[0]) if rows else None

    def item_prices(self, code):
        it = self._item(code)
        if not it:
            return []
        prices = []
        if num(it.get("unitCost")):
            prices.append(Price("Unit cost", num(it.get("unitCost")), self.currency))
        if num(it.get("unitPrice")):
            prices.append(Price("Unit price", num(it.get("unitPrice")), self.currency))
        return prices

    def sales_orders(self, code):
        orders = self._get(f"{self._company()}/salesOrders", filter="fullyShipped eq false",
                           expand="salesOrderLines", orderby="requestedDeliveryDate", top="50")
        result = []
        for o in orders:
            lines = [ln for ln in o.get("salesOrderLines", []) if ln.get("lineObjectNumber") == code]
            if lines:
                result.append(SalesOrder(number=o.get("number", ""), customer=o.get("customerName", ""),
                                         deliver_by=day(o.get("requestedDeliveryDate")),
                                         status=str(o.get("status", "")).lower() or "open",
                                         lines=[OrderLine(code, num(ln.get("quantity")), num(ln.get("unitPrice")))
                                                for ln in lines]))
        return result[:5]

    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        try:
            self.token()
            result.add("Microsoft sign-in", True, "token received")
        except ERPUnavailable as error:
            result.add("Microsoft sign-in", False, f"{error}: check tenant ID, client ID and secret")
            return result
        try:
            self._company()
            result.add("Company", True, f"found {self.company_name}")
            rows = self._get(f"{self._company()}/items", top="1")
            result.add("Read items", True, "can read items" if rows else "no items visible")
        except ERPUnavailable as error:
            result.add("Company and items", False, f"{error}: check the environment, company name and permissions")
            return result
        result.warn("Read-only", READ_ONLY_HINT)
        return result


def from_settings(values: dict, secrets: dict) -> DynamicsBCAdapter:
    import re
    if not re.fullmatch(r"[A-Za-z0-9.-]{3,100}", values["tenant_id"]) or \
            not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", values.get("environment") or "production"):
        raise ValueError("The tenant ID or environment name contains characters that are not allowed")
    base = f"{API}/{values['tenant_id']}/{values.get('environment') or 'production'}/api/v2.0"
    return DynamicsBCAdapter(HttpSource(base, headers={"Accept": "application/json"}),
                             TokenProvider(values["tenant_id"], values["client_id"], secrets["client_secret"]),
                             values["company_name"], values.get("currency") or "MYR")
