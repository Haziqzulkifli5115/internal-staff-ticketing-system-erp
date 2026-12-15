"""Generic adapter: any ERP with a JSON web API, described by a mapping instead of code.

The admin pastes a mapping (JSON) that says, for each lookup, which path to call and where the fields are in
the reply. {code} in a path is replaced by the (URL-encoded) item code. "list" is where the list of records is
in the reply ("" when the reply itself is the list, or a single record). Field locations use dots:
"vendor.name", "lines.0.qty". Only the lookups present in the mapping are switched on; "item" is required.

Example:
{
  "item":   {"path": "/items/{code}", "list": "", "fields": {"code": "sku", "name": "title", "uom": "unit"}},
  "stock":  {"path": "/stock?item={code}", "list": "data",
             "fields": {"warehouse": "location", "on_hand": "qty", "reserved": "allocated", "on_order": "incoming"}},
  "purchase_orders": {"path": "/purchase-orders?item={code}&open=1", "list": "data",
             "fields": {"number": "po", "supplier": "vendor.name", "ordered_on": "date", "due_on": "eta",
                        "status": "status", "qty": "qty", "received_qty": "received", "rate": "price"}},
  "item_prices": {"path": "/items/{code}/prices", "list": "prices",
             "fields": {"price_list": "type", "amount": "price", "currency": "currency", "supplier": "vendor"}},
  "sales_orders": {"path": "/sales-orders?item={code}&open=1", "list": "data",
             "fields": {"number": "so", "customer": "customer.name", "deliver_by": "due", "status": "status",
                        "qty": "qty", "rate": "price"}}
}
Rows of purchase and sales orders are order lines: lines with the same number are put together.
"""

import json
from urllib.parse import quote

from app.erp.base import READ_ONLY_HINT, ConnectionTest, ErpAdapter, ERPUnavailable, NotSupported
from app.erp.http import HttpSource, day, num
from app.erp.models import Item, OrderLine, Price, PurchaseOrder, SalesOrder, StockLine

LOOKUPS = ("stock", "purchase_orders", "item_prices", "sales_orders")


def dig(data, path: str):
    """'vendor.name' or 'lines.0.qty' inside a reply; None when it is not there."""
    if not path:
        return data
    for part in path.split("."):
        if isinstance(data, dict):
            data = data.get(part)
        elif isinstance(data, list) and part.isdigit() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


def check_mapping(mapping: dict) -> None:
    if not isinstance(mapping, dict) or "item" not in mapping:
        raise ValueError("The mapping needs at least an \"item\" entry")
    for name, spec in mapping.items():
        if name not in ("item",) + LOOKUPS:
            raise ValueError(f"Unknown lookup in the mapping: {name}")
        path = spec.get("path", "") if isinstance(spec, dict) else ""
        if not path.startswith("/") or "://" in path or ".." in path:
            raise ValueError(f"The path of {name} must start with / and stay on the API address")
        if not isinstance(spec.get("fields", {}), dict):
            raise ValueError(f"\"fields\" of {name} must be an object")


class GenericRestAdapter(ErpAdapter):
    provider = "generic_rest"
    label = "Generic REST API"

    def __init__(self, source, mapping: dict):
        check_mapping(mapping)
        self.src = source
        self.mapping = mapping
        self.capabilities = frozenset(t for t in LOOKUPS if t in mapping)

    def _records(self, lookup: str, code: str) -> list[dict]:
        spec = self.mapping[lookup]
        body = self.src.call("GET", spec["path"].replace("{code}", quote(code, safe="")))
        data = dig(body, spec.get("list", ""))
        rows = data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])
        fields = spec.get("fields", {})
        return [{ours: dig(row, theirs) for ours, theirs in fields.items()} for row in rows if isinstance(row, dict)]

    def item(self, code):
        rows = self._records("item", code)
        if not rows:
            return None
        r = rows[0]
        return Item(str(r.get("code") or code), str(r.get("name") or code), str(r.get("uom") or ""))

    def stock(self, code):
        return [StockLine(str(r.get("warehouse") or "Main"), num(r.get("on_hand")), num(r.get("reserved")),
                          num(r.get("on_order"))) for r in self._records("stock", code)]

    def _grouped(self, lookup: str, code: str) -> dict[str, list[dict]]:
        groups: dict[str, list[dict]] = {}
        for r in self._records(lookup, code):
            groups.setdefault(str(r.get("number") or ""), []).append(r)
        return groups

    def purchase_orders_for_item(self, code):
        result = []
        for number, rows in list(self._grouped("purchase_orders", code).items())[:5]:
            first = rows[0]
            ordered = sum(num(r.get("qty")) for r in rows)
            received = sum(num(r.get("received_qty")) for r in rows)
            result.append(PurchaseOrder(
                number=number, supplier=str(first.get("supplier") or ""), ordered_on=day(first.get("ordered_on")),
                due_on=day(first.get("due_on")), status=str(first.get("status") or "open"),
                received_pct=100 * received / ordered if ordered else 0,
                lines=[OrderLine(code, num(r.get("qty")), num(r.get("rate")) if r.get("rate") is not None else None,
                                 num(r.get("received_qty"))) for r in rows]))
        return result

    def purchase_order(self, number):
        raise NotSupported("the mapping looks orders up by item code")

    def item_prices(self, code):
        return [Price(str(r.get("price_list") or "Price"), num(r.get("amount")), str(r.get("currency") or "MYR"),
                      r.get("supplier")) for r in self._records("item_prices", code) if num(r.get("amount"))]

    def sales_orders(self, code):
        return [SalesOrder(number=number, customer=str(rows[0].get("customer") or ""),
                           deliver_by=day(rows[0].get("deliver_by")), status=str(rows[0].get("status") or "open"),
                           lines=[OrderLine(code, num(r.get("qty")), num(r.get("rate")) if r.get("rate") is not None
                                            else None) for r in rows])
                for number, rows in list(self._grouped("sales_orders", code).items())[:5]]

    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        try:
            self.src.call("GET", self.mapping["item"]["path"].replace("{code}", "PARTSDESK-TEST"), cache=False)
            result.add("Read items", True, "the item path answers")
        except ERPUnavailable as error:
            result.add("Read items", False, f"the item path did not answer ({error}); check the address and login")
            return result
        result.add("Lookups", True, "switched on: " + (", ".join(t.replace("_", " ") for t in sorted(self.capabilities))
                                                       or "items only"))
        result.warn("Read-only", READ_ONLY_HINT)
        return result


def from_settings(values: dict, secrets: dict) -> GenericRestAdapter:
    import re
    headers = {"Accept": "application/json"}
    if secrets.get("auth_value"):
        name = values.get("auth_header") or "Authorization"
        if not re.fullmatch(r"[A-Za-z0-9-]{1,60}", name):
            raise ValueError("The login header name may only contain letters, digits and -")
        headers[name] = secrets["auth_value"]
    return GenericRestAdapter(HttpSource(values["base_url"], headers=headers), json.loads(values["mapping"]))
