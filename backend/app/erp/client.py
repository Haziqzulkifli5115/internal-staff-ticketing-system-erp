"""Read-only access to the ERP (ERPNext), with a fake version that reads the mock data file.

Every method only READS. The ERPNext login (ERP_API_KEY) has the 'PartsDesk Read Only' role, so even a bug
here cannot change ERP data. Results are cached in Redis for a few minutes so a burst of questions does not
hammer the ERP. If the ERP is slow or down, ERPUnavailable is raised and the agent carries on without it.
"""

import json
import logging
from datetime import date, timedelta
from functools import lru_cache

import httpx
import redis

from app.cache import get_redis
from app.config import ROOT, get_settings

log = logging.getLogger(__name__)
CACHE_SECONDS = 300


class ERPUnavailable(Exception):
    pass


class ERPNextClient:
    def __init__(self):
        s = get_settings()
        self.http = httpx.Client(
            base_url=s.erp_url, timeout=httpx.Timeout(8.0, connect=3.0),
            headers={"Authorization": f"token {s.erp_api_key}:{s.erp_api_secret.get_secret_value()}"})

    def _get(self, path: str, params: dict | None = None) -> dict:
        key = "erp:" + path + ":" + json.dumps(params or {}, sort_keys=True)
        try:
            cached = get_redis().get(key)
            if cached:
                return json.loads(cached)
        except redis.RedisError:
            pass
        last_error = None
        for _ in range(2):   # one retry
            try:
                resp = self.http.get(path, params=params)
                if resp.status_code == 404:
                    return {"data": None}
                resp.raise_for_status()
                body = resp.json()
                try:
                    get_redis().setex(key, CACHE_SECONDS, json.dumps(body))
                except redis.RedisError:
                    pass
                return body
            except (httpx.HTTPError, ValueError) as error:
                last_error = error
        log.warning("ERP request %s failed: %s", path, last_error)
        raise ERPUnavailable(str(last_error))

    def _list(self, doctype: str, filters: list, fields: list[str], limit: int = 20, order: str | None = None):
        params = {"filters": json.dumps(filters), "fields": json.dumps(fields), "limit_page_length": limit}
        if order:
            params["order_by"] = order
        return self._get(f"/api/resource/{doctype}", params)["data"] or []

    def _doc(self, doctype: str, name: str) -> dict | None:
        return self._get(f"/api/resource/{doctype}/{name}")["data"]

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


class FakeERP:
    """Answers from data/erp/tekmotif_erp_data.json, shaped like ERPNext. For tests and offline demos."""

    def __init__(self):
        self.data = json.loads((ROOT / "data" / "erp" / "tekmotif_erp_data.json").read_text(encoding="utf-8"))
        self.items = {i["code"]: i for i in self.data["raw_materials"] + self.data["finished_goods"]}

    @staticmethod
    def _day(offset: int) -> str:
        return (date.today() + timedelta(days=offset)).isoformat()

    def _check(self, code: str):
        if code == "RM-DOWN-TEST":   # lets tests simulate an ERP outage
            raise ERPUnavailable("fake ERP outage")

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


@lru_cache
def get_erp():
    provider = get_settings().erp_provider
    if provider == "fake":
        return FakeERP()
    if provider == "erpnext":
        return ERPNextClient()
    raise ValueError(f"Unknown ERP_PROVIDER {provider!r} (use erpnext or fake)")
