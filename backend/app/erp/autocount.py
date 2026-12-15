"""AutoCount adapter: AutoCount's AOTG API (RESTful, through AutoCount's cloud gateway).

How AOTG works: the account book is activated with AOTG, which gives it an API key; an AOTG Client service on
the PC that hosts AutoCount relays requests from the AOTG cloud server. PartsDesk logs in with
POST /api/public/v1/TokenAuth/Authenticate {UserName, Password, ApiKey} and sends the access token it gets
in the "SOTC_AUTH" header, as AutoCount's own examples do.

The read methods available differ per AutoCount version and licence and are listed in the AOTG API reference
(swagger) of each installation, so their paths are settings ({code} is replaced by the item code). A lookup
whose path is empty is switched off. Replies are read by trying the usual AutoCount field names
(ItemCode, Description, BaseUOM, Location, BalQty, DocNo, DeliveryDate ...).
"""

from urllib.parse import quote

from app.erp.base import READ_ONLY_HINT, ConnectionTest, ErpAdapter, ERPUnavailable, NotSupported
from app.erp.http import HttpSource, day, num, pick
from app.erp.models import Item, OrderLine, Price, PurchaseOrder, SalesOrder, StockLine

AUTH_PATH = "/api/public/v1/TokenAuth/Authenticate"


def _find(body, key: str):
    """The first value named `key` (any case) anywhere in a reply: AOTG wraps answers differently."""
    if isinstance(body, dict):
        for k, v in body.items():
            if k.lower() == key.lower():
                return v
        for v in body.values():
            found = _find(v, key)
            if found is not None:
                return found
    elif isinstance(body, list):
        for v in body:
            found = _find(v, key)
            if found is not None:
                return found
    return None


def _rows(body) -> list[dict]:
    """A list of records, whether the reply is a list or wraps one in result/data/items."""
    if isinstance(body, list):
        return [r for r in body if isinstance(r, dict)]
    if isinstance(body, dict):
        for key in ("result", "data", "items", "value", "records"):
            inner = next((v for k, v in body.items() if k.lower() == key), None)
            if inner is not None:
                return _rows(inner)
        return [body]
    return []


def _lines(doc: dict) -> list[dict]:
    for key in ("Details", "Detail", "Lines", "Items", "DocumentLines"):
        value = pick(doc, key)
        if isinstance(value, list):
            return value
    return []


class AutoCountAdapter(ErpAdapter):
    provider = "autocount"
    label = "AutoCount"

    def __init__(self, source, username: str, password: str, book_api_key: str, paths: dict[str, str]):
        self.src = source
        self.login = {"UserName": username, "Password": password, "ApiKey": book_api_key}
        self.paths = {k: v for k, v in paths.items() if v}
        self.has_token = False
        tools = {"item_prices"} | {t for t in ("stock", "purchase_orders", "sales_orders") if t in self.paths}
        self.capabilities = frozenset(tools)

    def _authenticate(self) -> None:
        body = self.src.call("POST", AUTH_PATH, json_body=self.login, cache=False, ok_404=False)
        token = _find(body, "AccessToken") or (body if isinstance(body, str) else None)
        if not token:
            raise ERPUnavailable("no access token in the login reply")
        self.src.set_header("SOTC_AUTH", str(token))
        self.has_token = True

    def _get(self, kind: str, code: str):
        path = self.paths.get(kind)
        if not path:
            return None
        if not path.startswith("/"):
            raise ERPUnavailable("paths must start with /")
        url = path.replace("{code}", quote(code, safe=""))
        if not self.has_token:
            self._authenticate()
        try:
            return self.src.call("GET", url)
        except ERPUnavailable as error:
            if "401" not in str(error):
                raise
            self._authenticate()        # the token expired
            return self.src.call("GET", url)

    def _item(self, code: str) -> dict | None:
        rows = _rows(self._get("item", code))
        return next((r for r in rows if str(pick(r, "ItemCode", "Code", default="")).upper() == code), rows[0] if rows else None)

    def item(self, code):
        it = self._item(code)
        if not it:
            return None
        return Item(code, pick(it, "Description", "ItemDescription", "Desc", default=code),
                    pick(it, "BaseUOM", "SalesUOM", "UOM", default=""))

    def stock(self, code):
        rows = _rows(self._get("stock", code))
        return [StockLine(str(pick(r, "Location", "LocationCode", "Warehouse", default="Main")),
                          num(pick(r, "BalQty", "Balance", "Qty", "Quantity", "OnHandQty")),
                          num(pick(r, "ReservedQty", "Reserved")), num(pick(r, "POQty", "OnOrderQty", "OrderedQty")))
                for r in rows]

    def item_prices(self, code):
        it = self._item(code) or {}
        prices = []
        cost = num(pick(it, "StandardCost", "Cost", "PurchasePrice", "RefCost"))
        price = num(pick(it, "Price", "SellingPrice", "RefPrice", "UnitPrice"))
        if cost:
            prices.append(Price("Standard cost", cost, "MYR"))
        if price:
            prices.append(Price("Selling price", price, "MYR"))
        return prices

    def purchase_orders_for_item(self, code):
        result = []
        for doc in _rows(self._get("purchase_orders", code))[:5]:
            lines = _lines(doc) or [doc]
            mine = [ln for ln in lines if str(pick(ln, "ItemCode", default=code)).upper() == code]
            ordered = sum(num(pick(ln, "Qty", "Quantity")) for ln in mine)
            received = sum(num(pick(ln, "TransferedQty", "TransferredQty", "ReceivedQty")) for ln in mine)
            result.append(PurchaseOrder(
                number=str(pick(doc, "DocNo", "DocumentNo", default="")),
                supplier=str(pick(doc, "CreditorName", "CompanyName", "CreditorCode", default="")),
                ordered_on=day(pick(doc, "DocDate")), due_on=day(pick(doc, "DeliveryDate", "DueDate", "DocDate")),
                status=str(pick(doc, "Status", default="open")).lower(),
                received_pct=100 * received / ordered if ordered else 0,
                lines=[OrderLine(code, num(pick(ln, "Qty", "Quantity")), num(pick(ln, "UnitPrice", "Price")) or None,
                                 num(pick(ln, "TransferedQty", "TransferredQty", "ReceivedQty"))) for ln in mine]))
        return result

    def purchase_order(self, number):
        raise NotSupported("AOTG reads orders by its own internal id")

    def sales_orders(self, code):
        result = []
        for doc in _rows(self._get("sales_orders", code))[:5]:
            lines = [ln for ln in (_lines(doc) or [doc]) if str(pick(ln, "ItemCode", default=code)).upper() == code]
            result.append(SalesOrder(
                number=str(pick(doc, "DocNo", "DocumentNo", default="")),
                customer=str(pick(doc, "DebtorName", "CompanyName", "DebtorCode", default="")),
                deliver_by=day(pick(doc, "DeliveryDate", "DueDate", "DocDate")),
                status=str(pick(doc, "Status", default="open")).lower(),
                lines=[OrderLine(code, num(pick(ln, "Qty", "Quantity")), num(pick(ln, "UnitPrice", "Price")) or None)
                       for ln in lines]))
        return result

    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        try:
            self._authenticate()
            result.add("AOTG login", True, "access token received")
        except ERPUnavailable as error:
            result.add("AOTG login", False, f"AOTG refused the login or did not answer ({error}); check user, "
                                            "password and the account book's API key")
            return result
        try:
            self.src.call("GET", self.paths["item"].replace("{code}", "PARTSDESK-TEST"), cache=False)
            result.add("Read items", True, "the item path answers")
        except ERPUnavailable as error:
            result.add("Read items", False, f"the item path did not answer ({error}); copy it from your AOTG API reference")
        missing = [t.replace("_", " ") for t in ("stock", "purchase_orders", "sales_orders") if t not in self.paths]
        if missing:
            result.warn("Switched off", f"no path set for: {', '.join(missing)}; those questions go to people")
        result.warn("Read-only", READ_ONLY_HINT)
        return result


def from_settings(values: dict, secrets: dict) -> AutoCountAdapter:
    paths = {"item": values.get("path_item", ""), "stock": values.get("path_stock", ""),
             "purchase_orders": values.get("path_purchase_orders", ""), "sales_orders": values.get("path_sales_orders", "")}
    for name, path in paths.items():
        if path and (not path.startswith("/") or "://" in path or ".." in path):
            raise ValueError(f"The {name.replace('_', ' ')} path must start with / and stay on the AOTG server")
    source = HttpSource(values["base_url"], headers={"Content-Type": "application/json"})
    return AutoCountAdapter(source, values["username"], secrets["password"], secrets["book_api_key"], paths)
