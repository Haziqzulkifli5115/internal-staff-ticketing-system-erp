"""Odoo adapter: Odoo's JSON-2 API (Odoo 19 and newer).

Every call is POST /json/2/<model>/<method> with "Authorization: bearer <API key>" and, when the server
hosts several databases, "X-Odoo-Database". Only `search_read` and `has_access` are called: reading.

Odoo model           PartsDesk
product.product      Item (default_code = item code)
stock.quant          StockLine (internal locations only)
purchase.order(.line) PurchaseOrder
mrp.production       WorkOrder (needs the Manufacturing app)
mrp.bom(.line)       Bom, part cost from the components' cost (standard_price)
product.supplierinfo Price (vendor prices), plus the product's sales price
sale.order(.line)    SalesOrder
"""

from app.erp.base import ALL_TOOLS, READ_ONLY_HINT, ConnectionTest, ErpAdapter, ERPUnavailable
from app.erp.http import HttpSource, day, num
from app.erp.models import (Bom, BomLine, Item, MaterialNeed, OrderLine, Price, PurchaseOrder, SalesOrder,
                            StockLine, WorkOrder)

PO_STATES = {"draft": "draft", "sent": "RFQ sent", "to approve": "waiting for approval", "purchase": "confirmed",
             "done": "locked", "cancel": "cancelled"}
MO_STATES = {"draft": "draft", "confirmed": "confirmed", "progress": "in progress", "to_close": "to close",
             "done": "done", "cancel": "cancelled"}
SO_STATES = {"draft": "quotation", "sent": "quotation sent", "sale": "confirmed", "done": "locked",
             "cancel": "cancelled"}


def _name(many2one) -> str:
    """Odoo returns links as [id, "Display name"]."""
    return many2one[1] if isinstance(many2one, list) and len(many2one) > 1 else ""


def _id(many2one):
    return many2one[0] if isinstance(many2one, list) and many2one else many2one


class OdooAdapter(ErpAdapter):
    provider = "odoo"
    label = "Odoo"
    capabilities = frozenset(ALL_TOOLS)

    def __init__(self, source, currency: str = "MYR"):
        self.src = source
        self.currency = currency

    def _read(self, model: str, domain: list, fields: list[str], limit: int = 20, order: str | None = None,
              cache: bool = True) -> list[dict]:
        body = {"domain": domain, "fields": fields, "limit": limit}
        if order:
            body["order"] = order
        return self.src.call("POST", f"/json/2/{model}/search_read", json_body=body, cache=cache, ok_404=False) or []

    def _product(self, code: str) -> dict | None:
        rows = self._read("product.product", [["default_code", "=", code]],
                          ["id", "default_code", "name", "uom_id", "product_tmpl_id", "list_price", "standard_price"], 1)
        return rows[0] if rows else None

    def item(self, code):
        p = self._product(code)
        return Item(p.get("default_code") or code, p.get("name") or code, _name(p.get("uom_id"))) if p else None

    def stock(self, code):
        p = self._product(code)
        if not p:
            return []
        quants = self._read("stock.quant", [["product_id", "=", p["id"]], ["location_id.usage", "=", "internal"]],
                            ["location_id", "quantity", "reserved_quantity"], 100)
        by_location: dict[str, StockLine] = {}
        for q in quants:
            line = by_location.setdefault(_name(q.get("location_id")), StockLine(_name(q.get("location_id")), 0))
            line.on_hand += num(q.get("quantity"))
            line.reserved += num(q.get("reserved_quantity"))
        return list(by_location.values())

    def _orders(self, ids: list, only_open: bool = True) -> list[PurchaseOrder]:
        if not ids:
            return []
        orders = self._read("purchase.order", [["id", "in", ids]],
                            ["id", "name", "partner_id", "date_order", "date_planned", "state"], len(ids),
                            "date_planned asc")
        lines = self._read("purchase.order.line", [["order_id", "in", ids]],
                           ["order_id", "product_id", "product_qty", "qty_received", "price_unit"], 500)
        result = []
        for o in orders:
            own = [ln for ln in lines if _id(ln.get("order_id")) == o["id"]]
            ordered = sum(num(ln.get("product_qty")) for ln in own)
            received = sum(num(ln.get("qty_received")) for ln in own)
            result.append(PurchaseOrder(
                number=o["name"], supplier=_name(o.get("partner_id")), ordered_on=day(o.get("date_order")),
                due_on=day(o.get("date_planned")), status=PO_STATES.get(o.get("state"), str(o.get("state"))),
                received_pct=100 * received / ordered if ordered else 0,
                lines=[OrderLine(self._code_of(ln.get("product_id")), num(ln.get("product_qty")),
                                 num(ln.get("price_unit")), num(ln.get("qty_received"))) for ln in own]))
        return result

    @staticmethod
    def _code_of(product_link) -> str:
        """'[RM-FST-M10B] Hex bolt' -> 'RM-FST-M10B' (Odoo shows the internal reference in brackets)."""
        text = _name(product_link)
        return text[1:text.index("]")] if text.startswith("[") and "]" in text else text

    def purchase_orders_for_item(self, code):
        p = self._product(code)
        if not p:
            return []
        lines = self._read("purchase.order.line",
                           [["product_id", "=", p["id"]], ["order_id.state", "in", ["purchase", "to approve"]]],
                           ["order_id", "product_qty", "qty_received"], 50)
        open_ids = sorted({_id(ln["order_id"]) for ln in lines if num(ln.get("qty_received")) < num(ln.get("product_qty"))})
        return self._orders(open_ids[:5])

    def purchase_order(self, number):
        rows = self._read("purchase.order", [["name", "=", number]], ["id"], 1)
        orders = self._orders([rows[0]["id"]]) if rows else []
        return orders[0] if orders else None

    def work_orders(self, code):
        p = self._product(code)
        if not p:
            return []
        mos = self._read("mrp.production", [["product_id", "=", p["id"]],
                                            ["state", "in", ["confirmed", "progress", "to_close"]]],
                         ["id", "name", "product_qty", "date_start", "state"], 5, "date_start asc")
        result = []
        for mo in mos:
            moves = self._read("stock.move", [["raw_material_production_id", "=", mo["id"]]],
                               ["product_id", "product_uom_qty"], 100)
            comp_ids = sorted({_id(m["product_id"]) for m in moves})
            stock = {c["id"]: num(c.get("qty_available")) for c in
                     self._read("product.product", [["id", "in", comp_ids]], ["id", "qty_available"], len(comp_ids) or 1)}
            result.append(WorkOrder(
                number=mo["name"], item_code=code, qty=num(mo.get("product_qty")), start_on=day(mo.get("date_start")),
                status=MO_STATES.get(mo.get("state"), str(mo.get("state"))),
                materials=[MaterialNeed(self._code_of(m["product_id"]), num(m.get("product_uom_qty")),
                                        stock.get(_id(m["product_id"]), 0)) for m in moves]))
        return result

    def bom(self, code):
        p = self._product(code)
        if not p:
            return None
        tmpl = _id(p.get("product_tmpl_id"))
        boms = self._read("mrp.bom", ["|", ["product_id", "=", p["id"]],
                                      "&", ["product_id", "=", False], ["product_tmpl_id", "=", tmpl]],
                          ["id", "code", "product_qty"], 1, "sequence asc")
        if not boms:
            return None
        b = boms[0]
        lines = self._read("mrp.bom.line", [["bom_id", "=", b["id"]]], ["product_id", "product_qty"], 200)
        comp_ids = sorted({_id(ln["product_id"]) for ln in lines})
        cost = {c["id"]: num(c.get("standard_price")) for c in
                self._read("product.product", [["id", "in", comp_ids]], ["id", "standard_price"], len(comp_ids) or 1)}
        per = num(b.get("product_qty")) or 1            # a BOM can be written for e.g. 100 pieces
        out = [BomLine(self._code_of(ln["product_id"]), num(ln.get("product_qty")) / per,
                       round(num(ln.get("product_qty")) / per * cost.get(_id(ln["product_id"]), 0), 4)) for ln in lines]
        return Bom(number=b.get("code") or f"BOM {b['id']}", item_code=code, lines=out,
                   material_cost=round(sum(ln.amount or 0 for ln in out), 4))

    def item_prices(self, code):
        p = self._product(code)
        if not p:
            return []
        vendors = self._read("product.supplierinfo", [["product_tmpl_id", "=", _id(p.get("product_tmpl_id"))]],
                             ["partner_id", "price", "currency_id"], 20)
        prices = [Price("Vendor price", num(v.get("price")), _name(v.get("currency_id")) or self.currency,
                        _name(v.get("partner_id")) or None) for v in vendors]
        if num(p.get("list_price")):
            prices.append(Price("Sales price", num(p.get("list_price")), self.currency))
        return prices

    def sales_orders(self, code):
        p = self._product(code)
        if not p:
            return []
        lines = self._read("sale.order.line", [["product_id", "=", p["id"]], ["order_id.state", "=", "sale"]],
                           ["order_id", "product_uom_qty", "price_unit"], 50)
        ids = sorted({_id(ln["order_id"]) for ln in lines})[:5]
        if not ids:
            return []
        orders = self._read("sale.order", [["id", "in", ids]],
                            ["id", "name", "partner_id", "commitment_date", "expected_date", "state"], len(ids))
        return [SalesOrder(number=o["name"], customer=_name(o.get("partner_id")),
                           deliver_by=day(o.get("commitment_date") or o.get("expected_date")),
                           status=SO_STATES.get(o.get("state"), str(o.get("state"))),
                           lines=[OrderLine(code, num(ln.get("product_uom_qty")), num(ln.get("price_unit")))
                                  for ln in lines if _id(ln["order_id"]) == o["id"]])
                for o in orders]

    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        try:
            rows = self._read("product.product", [], ["id", "default_code"], 1, cache=False)
            result.add("Login and read products", True, f"{'found products' if rows else 'no products yet'}")
        except ERPUnavailable as error:
            result.add("Login and read products", False, f"Odoo did not accept the key or did not answer ({error})")
            return result
        try:
            can_write = self.src.call("POST", "/json/2/product.product/has_access",
                                      json_body={"operation": "write"}, cache=False, ok_404=False)
            result.add("Read-only", not can_write, "the key cannot change products" if not can_write else
                       "this key CAN change products: use a user with read-only access")
        except ERPUnavailable:
            result.warn("Read-only", READ_ONLY_HINT)
        for tool, model in (("work_orders", "mrp.production"), ("purchase_orders", "purchase.order"),
                            ("sales_orders", "sale.order")):
            try:
                self._read(model, [], ["id"], 1, cache=False)
            except ERPUnavailable:
                result.warn(f"{model}", f"not available (app not installed or no access): {tool.replace('_', ' ')} "
                                        "questions will go to people")
        return result


def from_settings(values: dict, secrets: dict) -> OdooAdapter:
    headers = {"Authorization": f"bearer {secrets['api_key']}", "User-Agent": "PartsDesk"}
    if values.get("database"):
        headers["X-Odoo-Database"] = values["database"]
    return OdooAdapter(HttpSource(values["base_url"], headers=headers), values.get("currency") or "MYR")
