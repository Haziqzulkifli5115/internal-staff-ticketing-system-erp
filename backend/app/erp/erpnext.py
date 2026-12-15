"""ERPNext adapter: the working example of an ERP connection (docs/ERP_INTEGRATION.md has the others).

ERPNextAPI talks to ERPNext's REST API with a token for the 'PartsDesk Read Only' user (scripts/seed_erp.py
creates it), so even a bug here cannot change ERP data. Answers are cached in Redis for a few minutes, so a
burst of questions does not hammer the ERP. ERPNextAdapter turns ERPNext's records into the common format.
"""

import hashlib
import json
import logging
from datetime import date, timedelta
from urllib.parse import quote

import httpx
import redis

from app.cache import get_redis
from app.config import ROOT
from app.erp.base import ALL_TOOLS, ConnectionTest, ErpAdapter, ERPUnavailable
from app.erp.models import (Bom, BomLine, Item, MaterialNeed, OrderLine, Price, PurchaseOrder, SalesOrder,
                            StockLine, WorkOrder)

log = logging.getLogger(__name__)
CACHE_SECONDS = 300


class ERPNextAPI:
    """Raw ERPNext REST calls. Returns ERPNext's own JSON."""

    def __init__(self, base_url: str, api_key: str, api_secret: str):
        self.base_url = base_url.rstrip("/")
        # Cache entries belong to this ERP: switching ERP never shows the old one's data
        self.cache_prefix = "erp:" + hashlib.sha256(self.base_url.encode()).hexdigest()[:12] + ":"
        self.http = httpx.Client(base_url=self.base_url, timeout=httpx.Timeout(8.0, connect=3.0),
                                 follow_redirects=False,
                                 headers={"Authorization": f"token {api_key}:{api_secret}"})

    def _get(self, path: str, params: dict | None = None, cache: bool = True) -> dict:
        key = self.cache_prefix + path + ":" + json.dumps(params or {}, sort_keys=True)
        if cache:
            try:
                cached = get_redis().get(key)
                if cached:
                    return json.loads(cached)
            except redis.RedisError:
                pass
        last_error: Exception | None = None
        for _ in range(2):   # one retry
            try:
                resp = self.http.get(path, params=params)
                if resp.status_code == 404:
                    return {"data": None}
                resp.raise_for_status()
                body = resp.json()
                if cache:
                    try:
                        get_redis().setex(key, CACHE_SECONDS, json.dumps(body))
                    except redis.RedisError:
                        pass
                return body
            except (httpx.HTTPError, ValueError) as error:
                last_error = error
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (401, 403):
                    break   # a refused login does not get better by retrying
        log.warning("ERPNext request %s failed: %s", path, type(last_error).__name__)
        raise ERPUnavailable(type(last_error).__name__)

    def _list(self, doctype: str, filters: list, fields: list[str], limit: int = 20, order: str | None = None):
        params = {"filters": json.dumps(filters), "fields": json.dumps(fields), "limit_page_length": limit}
        if order:
            params["order_by"] = order
        return self._get(f"/api/resource/{quote(doctype)}", params)["data"] or []

    def _doc(self, doctype: str, name: str) -> dict | None:
        return self._get(f"/api/resource/{quote(doctype)}/{quote(name, safe='')}")["data"]

    # ---- connection test
    def check_login(self) -> str:
        return self._get("/api/method/frappe.auth.get_logged_user", cache=False)["message"]

    def any_item(self) -> str | None:
        rows = self._get("/api/resource/Item", {"limit_page_length": 1}, cache=False)["data"] or []
        return rows[0]["name"] if rows else None

    def can_write(self, code: str) -> bool:
        body = self._get("/api/method/frappe.client.has_permission",
                         {"doctype": "Item", "docname": code, "perm_type": "write"}, cache=False)
        return bool((body.get("message") or {}).get("has_permission"))

    # ---- lookups
    def item(self, code: str) -> dict | None:
        return self._doc("Item", code)

    def stock(self, code: str) -> list[dict]:
        return self._list("Bin", [["item_code", "=", code]],
                          ["warehouse", "actual_qty", "reserved_qty", "ordered_qty", "projected_qty"])

    def purchase_orders_for_item(self, code: str) -> list[dict]:
        orders = self._list("Purchase Order",
                            [["Purchase Order Item", "item_code", "=", code], ["docstatus", "=", 1],
                             ["status", "not in", ["Completed", "Closed", "Cancelled"]]],
                            ["name", "supplier", "transaction_date", "schedule_date", "status", "per_received"],
                            order="schedule_date asc")
        return [self.purchase_order(o["name"]) for o in orders[:5]]

    def purchase_order(self, number: str) -> dict | None:
        return self._doc("Purchase Order", number)

    def work_orders(self, code: str) -> list[dict]:
        orders = self._list("Work Order", [["production_item", "=", code], ["docstatus", "=", 1],
                                           ["status", "not in", ["Completed", "Stopped", "Cancelled"]]],
                            ["name"], order="planned_start_date asc")
        return [self._doc("Work Order", o["name"]) for o in orders[:5]]

    def bom(self, code: str) -> dict | None:
        boms = self._list("BOM", [["item", "=", code], ["is_default", "=", 1], ["docstatus", "=", 1]], ["name"])
        return self._doc("BOM", boms[0]["name"]) if boms else None

    def item_prices(self, code: str) -> list[dict]:
        return self._list("Item Price", [["item_code", "=", code]],
                          ["price_list", "price_list_rate", "currency", "supplier"])

    def sales_orders(self, code: str) -> list[dict]:
        orders = self._list("Sales Order",
                            [["Sales Order Item", "item_code", "=", code], ["docstatus", "=", 1],
                             ["status", "not in", ["Completed", "Closed", "Cancelled"]]],
                            ["name"], order="delivery_date asc")
        return [self._doc("Sales Order", o["name"]) for o in orders[:5]]


class FakeERPNextAPI:
    """Answers from data/erp/tekmotif_erp_data.json in ERPNext's own shapes, so the ERPNext adapter's
    translation is tested too. ERP_PROVIDER=fake: for tests and offline demos."""

    def __init__(self):
        self.data = json.loads((ROOT / "data" / "erp" / "tekmotif_erp_data.json").read_text(encoding="utf-8"))
        self.items = {i["code"]: i for i in self.data["raw_materials"] + self.data["finished_goods"]}

    @staticmethod
    def _day(offset: int) -> str:
        return (date.today() + timedelta(days=offset)).isoformat()

    def _check(self, code: str):
        if code == "RM-DOWN-TEST":   # lets tests simulate an ERP outage
            raise ERPUnavailable("fake ERP outage")

    def check_login(self):
        return "fake@tekmotif.test"

    def any_item(self):
        return next(iter(self.items))

    def can_write(self, code):
        return False

    def item(self, code):
        self._check(code)
        i = self.items.get(code)
        return {"item_code": code, "item_name": i["name"], "stock_uom": i.get("uom", "Nos")} if i else None

    def stock(self, code):
        self._check(code)
        i = self.items.get(code)
        warehouse = "Stores - TAC" if code.startswith("RM-") else "Finished Goods - TAC"
        return [{"warehouse": warehouse, "actual_qty": i["stock"], "reserved_qty": 0, "ordered_qty": 0,
                 "projected_qty": i["stock"]}] if i else []

    def _po(self, n, po):
        received = po.get("received", 0)
        return {"name": f"PUR-ORD-2026-{n:05d}", "supplier": po["supplier"], "transaction_date": self._day(po["ordered"]),
                "schedule_date": self._day(po["due"]), "status": "To Receive and Bill", "per_received": received * 100,
                "items": [{"item_code": c, "qty": q, "rate": r, "received_qty": q * received} for c, q, r in po["items"]]}

    def purchase_orders_for_item(self, code):
        self._check(code)
        return [self._po(n, po) for n, po in enumerate(self.data["purchase_orders"], 1)
                if any(c == code for c, _, _ in po["items"]) and po.get("received", 0) < 1]

    def purchase_order(self, number):
        for n, po in enumerate(self.data["purchase_orders"], 1):
            if number == f"PUR-ORD-2026-{n:05d}":
                return self._po(n, po)
        return None

    def work_orders(self, code):
        self._check(code)
        fg = self.items.get(code)
        out = []
        for n, wo in enumerate(self.data["work_orders"], 1):
            if wo["item"] == code and fg:
                out.append({"name": f"MFG-WO-2026-{n:05d}", "production_item": code, "qty": wo["qty"],
                            "planned_start_date": self._day(wo["start"]), "status": "Not Started",
                            "required_items": [{"item_code": c, "required_qty": q * wo["qty"],
                                                "available_qty_at_source_warehouse": self.items[c]["stock"]}
                                               for c, q in fg["bom"]]})
        return out

    def bom(self, code):
        self._check(code)
        fg = self.items.get(code)
        if not fg or "bom" not in fg:
            return None
        lines = [{"item_code": c, "qty": q, "rate": self.items[c]["rate"], "amount": round(q * self.items[c]["rate"], 2)}
                 for c, q in fg["bom"]]
        return {"name": f"BOM-{code}-001", "item": code, "items": lines,
                "total_cost": round(sum(line["amount"] for line in lines), 2)}

    def item_prices(self, code):
        self._check(code)
        i = self.items.get(code)
        if not i:
            return []
        if "rate" in i:
            return [{"price_list": "Standard Buying", "price_list_rate": i["rate"], "currency": "MYR", "supplier": None},
                    {"price_list": "Standard Buying", "price_list_rate": i["rate"], "currency": "MYR",
                     "supplier": i["supplier"]}]
        return [{"price_list": "Standard Selling", "price_list_rate": i["price"], "currency": "MYR", "supplier": None}]

    def sales_orders(self, code):
        self._check(code)
        return [{"name": f"SAL-ORD-2026-{n:05d}", "customer": so["customer"], "delivery_date": self._day(so["due"]),
                 "status": "To Deliver and Bill", "items": [{"item_code": c, "qty": q, "rate": r} for c, q, r in so["items"]]}
                for n, so in enumerate(self.data["sales_orders"], 1) if any(c == code for c, _, _ in so["items"])]



def _status(doc: dict) -> str:
    """ERPNext can leave the text status at 'Draft' on a document that was submitted; trust docstatus."""
    status = doc.get("status") or ""
    if doc.get("docstatus") == 1 and status in ("", "Draft"):
        return "submitted (open)"
    if doc.get("docstatus") == 2:
        return "cancelled"
    return status or "unknown"


def _f(value) -> float:
    return float(value or 0)


class ERPNextAdapter(ErpAdapter):
    provider = "erpnext"
    label = "ERPNext"
    capabilities = frozenset(ALL_TOOLS)

    def __init__(self, api: ERPNextAPI | FakeERPNextAPI):
        self.api = api

    # ---- translation into the common format
    @staticmethod
    def _po(doc: dict) -> PurchaseOrder:
        return PurchaseOrder(
            number=doc["name"], supplier=doc.get("supplier", ""), ordered_on=doc.get("transaction_date"),
            due_on=doc.get("schedule_date"), status=_status(doc), received_pct=_f(doc.get("per_received")),
            lines=[OrderLine(line["item_code"], _f(line.get("qty")), line.get("rate"), _f(line.get("received_qty")))
                   for line in doc.get("items", [])])

    def item(self, code):
        doc = self.api.item(code)
        return Item(doc.get("item_code", code), doc.get("item_name", code), doc.get("stock_uom", "")) if doc else None

    def stock(self, code):
        return [StockLine(b["warehouse"], _f(b.get("actual_qty")), _f(b.get("reserved_qty")), _f(b.get("ordered_qty")))
                for b in self.api.stock(code)]

    def purchase_orders_for_item(self, code):
        return [self._po(doc) for doc in self.api.purchase_orders_for_item(code) if doc]

    def purchase_order(self, number):
        doc = self.api.purchase_order(number)
        return self._po(doc) if doc else None

    def work_orders(self, code):
        return [WorkOrder(number=doc["name"], item_code=doc.get("production_item", code), qty=_f(doc.get("qty")),
                          start_on=doc.get("planned_start_date"), status=_status(doc),
                          materials=[MaterialNeed(line["item_code"], _f(line.get("required_qty")),
                                                  _f(line.get("available_qty_at_source_warehouse")))
                                     for line in doc.get("required_items", [])])
                for doc in self.api.work_orders(code) if doc]

    def bom(self, code):
        doc = self.api.bom(code)
        if not doc:
            return None
        return Bom(number=doc["name"], item_code=doc.get("item", code),
                   lines=[BomLine(line["item_code"], _f(line.get("qty")), line.get("amount"))
                          for line in doc.get("items", [])],
                   material_cost=doc.get("total_cost"))

    def item_prices(self, code):
        return [Price(p["price_list"], _f(p.get("price_list_rate")), p.get("currency") or "MYR", p.get("supplier"))
                for p in self.api.item_prices(code)]

    def sales_orders(self, code):
        return [SalesOrder(number=doc["name"], customer=doc.get("customer", ""), deliver_by=doc.get("delivery_date"),
                           status=_status(doc),
                           lines=[OrderLine(line["item_code"], _f(line.get("qty")), line.get("rate"))
                                  for line in doc.get("items", [])])
                for doc in self.api.sales_orders(code) if doc]

    # ---- the admin's "Test connection"
    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        try:
            user = self.api.check_login()
            result.add("Login", True, f"logged in as {user}")
        except ERPUnavailable as error:
            result.add("Login", False, f"ERPNext did not accept the login or did not answer ({error})")
            return result
        try:
            code = self.api.any_item()
            if not result.add("Read items", code is not None, "can read items" if code else "no items visible"):
                return result
            writable = self.api.can_write(code)
            result.add("Read-only", not writable, "the login cannot change ERP data" if not writable else
                       "this login CAN change ERP data: give it a read-only role")
        except ERPUnavailable as error:
            result.add("Read items", False, f"could not read ({error})")
        return result


def from_settings(values: dict, secrets: dict) -> ERPNextAdapter:
    return ERPNextAdapter(ERPNextAPI(values["base_url"], values["api_key"], secrets["api_secret"]))
