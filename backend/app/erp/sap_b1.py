"""SAP Business One adapter (also the version for SAP HANA): the Service Layer (OData v4) under /b1s/v2.

Login: POST /b1s/v2/Login with company database, user and password returns a session cookie (B1SESSION),
which the HTTP client keeps. Sessions expire after about 30 minutes; a refused request logs in again once.

Service Layer entity                    PartsDesk
Items (+ ItemWarehouseInfoCollection)   Item, StockLine (in stock, committed, ordered per warehouse)
PurchaseOrders (+ DocumentLines)        PurchaseOrder
ProductionOrders (+ lines)              WorkOrder
ProductTrees (+ lines)                  Bom (line price x quantity as material cost)
Items.ItemPrices + PriceLists           Price
Orders (+ DocumentLines)                SalesOrder
"""

from app.erp.base import ALL_TOOLS, READ_ONLY_HINT, ConnectionTest, ErpAdapter, ERPUnavailable
from app.erp.http import HttpSource, day, num, odata_quote
from app.erp.models import (Bom, BomLine, Item, MaterialNeed, OrderLine, Price, PurchaseOrder, SalesOrder,
                            StockLine, WorkOrder)

ROOT = "/b1s/v2/"
DOC_STATUS = {"bost_Open": "open", "bost_Close": "closed", "bost_Paid": "paid", "bost_Delivered": "delivered"}
PROD_STATUS = {"boposPlanned": "planned", "boposReleased": "released", "boposClosed": "closed",
               "boposCancelled": "cancelled"}


class SapB1Adapter(ErpAdapter):
    provider = "sap_b1"
    label = "SAP Business One"
    capabilities = frozenset(ALL_TOOLS)

    def __init__(self, source, company_db: str, username: str, password: str):
        self.src = source
        self.login_body = {"CompanyDB": company_db, "UserName": username, "Password": password}
        self.logged_in = False
        self._price_lists: dict[int, str] | None = None

    def _login(self) -> None:
        self.src.call("POST", ROOT + "Login", json_body=self.login_body, cache=False, ok_404=False)
        self.logged_in = True

    def _get(self, path: str, **query):
        params = {f"${k}": v for k, v in query.items()}
        if not self.logged_in:
            self._login()
        try:
            return self.src.call("GET", ROOT + path, params=params)
        except ERPUnavailable as error:
            if "401" not in str(error):
                raise
            self._login()             # the session expired
            return self.src.call("GET", ROOT + path, params=params)

    def _rows(self, path: str, **query) -> list[dict]:
        body = self._get(path, **query)
        return (body or {}).get("value", []) if isinstance(body, dict) else []

    def _item(self, code: str) -> dict | None:
        return self._get(f"Items({odata_quote(code)})",
                         select="ItemCode,ItemName,InventoryUOM,ItemWarehouseInfoCollection,ItemPrices")

    def item(self, code):
        it = self._item(code)
        return Item(it.get("ItemCode", code), it.get("ItemName") or code, it.get("InventoryUOM") or "") if it else None

    def stock(self, code):
        it = self._item(code) or {}
        return [StockLine(w.get("WarehouseCode", ""), num(w.get("InStock")), num(w.get("Committed")), num(w.get("Ordered")))
                for w in it.get("ItemWarehouseInfoCollection", []) if num(w.get("InStock")) or num(w.get("Ordered"))]

    def _documents(self, entity: str, code: str) -> list[dict]:
        """Open documents that contain the item. Uses an `any` filter; older Service Layers that refuse it
        get the latest open documents filtered here instead."""
        select = "DocNum,CardName,DocDate,DocDueDate,DocumentStatus,DocumentLines"
        try:
            return self._rows(entity, filter=f"DocumentStatus eq 'bost_Open' and "
                                             f"DocumentLines/any(d: d/ItemCode eq {odata_quote(code)})",
                              select=select, orderby="DocDueDate", top="5")
        except ERPUnavailable as error:
            if "400" not in str(error):
                raise
            docs = self._rows(entity, filter="DocumentStatus eq 'bost_Open'", select=select,
                              orderby="DocDueDate", top="100")
            return [d for d in docs if any(ln.get("ItemCode") == code for ln in d.get("DocumentLines", []))][:5]

    @staticmethod
    def _po(d: dict) -> PurchaseOrder:
        lines = d.get("DocumentLines", [])
        ordered = sum(num(ln.get("Quantity")) for ln in lines)
        open_qty = sum(num(ln.get("RemainingOpenQuantity")) for ln in lines)
        return PurchaseOrder(
            number=str(d.get("DocNum", "")), supplier=d.get("CardName", ""), ordered_on=day(d.get("DocDate")),
            due_on=day(d.get("DocDueDate")), status=DOC_STATUS.get(d.get("DocumentStatus"), "open"),
            received_pct=100 * (ordered - open_qty) / ordered if ordered else 0,
            lines=[OrderLine(ln.get("ItemCode", ""), num(ln.get("Quantity")), num(ln.get("Price")),
                             num(ln.get("Quantity")) - num(ln.get("RemainingOpenQuantity"))) for ln in lines])

    def purchase_orders_for_item(self, code):
        return [self._po(d) for d in self._documents("PurchaseOrders", code)]

    def purchase_order(self, number):
        if not number.isdigit():
            return None
        docs = self._rows("PurchaseOrders", filter=f"DocNum eq {int(number)}",
                          select="DocNum,CardName,DocDate,DocDueDate,DocumentStatus,DocumentLines", top="1")
        return self._po(docs[0]) if docs else None

    def _in_stock(self, code: str) -> float:
        return sum(s.on_hand for s in self.stock(code))

    def work_orders(self, code):
        orders = self._rows("ProductionOrders",
                            filter=f"ItemNo eq {odata_quote(code)} and (ProductionOrderStatus eq 'boposPlanned' "
                                   "or ProductionOrderStatus eq 'boposReleased')",
                            select="DocumentNumber,ItemNo,PlannedQuantity,StartDate,ProductionOrderStatus,"
                                   "ProductionOrderLines", orderby="StartDate", top="5")
        return [WorkOrder(number=str(o.get("DocumentNumber", "")), item_code=code, qty=num(o.get("PlannedQuantity")),
                          start_on=day(o.get("StartDate")),
                          status=PROD_STATUS.get(o.get("ProductionOrderStatus"), "open"),
                          materials=[MaterialNeed(ln.get("ItemNo", ""),
                                                  num(ln.get("PlannedQuantity")) - num(ln.get("IssuedQuantity")),
                                                  self._in_stock(ln.get("ItemNo", "")))
                                     for ln in o.get("ProductionOrderLines", [])[:15]])
                for o in orders]

    def bom(self, code):
        tree = self._get(f"ProductTrees({odata_quote(code)})")
        if not tree:
            return None
        per = num(tree.get("Quantity")) or 1
        lines = [BomLine(ln.get("ItemCode", ""), num(ln.get("Quantity")) / per,
                         round(num(ln.get("Quantity")) * num(ln.get("Price")) / per, 4))
                 for ln in tree.get("ProductTreeLines", [])]
        return Bom(number=tree.get("TreeCode", code), item_code=code, lines=lines,
                   material_cost=round(sum(ln.amount or 0 for ln in lines), 4))

    def _list_names(self) -> dict[int, str]:
        if self._price_lists is None:
            self._price_lists = {int(p["PriceListNo"]): p.get("PriceListName", "")
                                 for p in self._rows("PriceLists", select="PriceListNo,PriceListName", top="100")}
        return self._price_lists

    def item_prices(self, code):
        it = self._item(code) or {}
        names = self._list_names()
        return [Price(names.get(int(p.get("PriceList", 0)), f"Price list {p.get('PriceList')}"), num(p.get("Price")),
                      p.get("Currency") or "MYR")
                for p in it.get("ItemPrices", []) if num(p.get("Price"))]

    def sales_orders(self, code):
        return [SalesOrder(number=str(d.get("DocNum", "")), customer=d.get("CardName", ""),
                           deliver_by=day(d.get("DocDueDate")), status=DOC_STATUS.get(d.get("DocumentStatus"), "open"),
                           lines=[OrderLine(ln.get("ItemCode", ""), num(ln.get("Quantity")), num(ln.get("Price")))
                                  for ln in d.get("DocumentLines", [])])
                for d in self._documents("Orders", code)]

    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        try:
            self._login()
            result.add("Login", True, f"logged in to {self.login_body['CompanyDB']}")
        except ERPUnavailable as error:
            result.add("Login", False, f"the Service Layer refused the login or did not answer ({error})")
            return result
        try:
            rows = self._rows("Items", select="ItemCode", top="1")
            result.add("Read items", True, "can read items" if rows else "no items visible")
        except ERPUnavailable as error:
            result.add("Read items", False, f"could not read items ({error})")
        result.warn("Read-only", READ_ONLY_HINT)
        return result


def from_settings(values: dict, secrets: dict) -> SapB1Adapter:
    source = HttpSource(values["base_url"], verify=values.get("allow_self_signed") != "true")
    return SapB1Adapter(source, values["company_db"], values["username"], secrets["password"])
