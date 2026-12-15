"""SAP S/4HANA adapter: SAP's released OData V2 APIs, read with a display-only user.

Service (under /sap/opu/odata/sap/)           Entity                       PartsDesk
API_PRODUCT_SRV                               A_Product (+ to_Description)  Item
API_MATERIAL_STOCK_SRV                        A_MatlStkInAcctMod            StockLine (unrestricted stock)
API_PURCHASEORDER_PROCESS_SRV                 A_PurchaseOrder(Item)         PurchaseOrder (+ schedule lines)
API_PRODUCTION_ORDER_2_SRV                    A_ProductionOrder_2           WorkOrder (+ components)
API_BILL_OF_MATERIAL_SRV;v=0002               MaterialBOM                   Bom
API_INFORECORD_PROCESS_SRV                    A_PurchasingInfoRecord        Price (purchasing info records)
API_SALES_ORDER_SRV                           A_SalesOrder(Item)            SalesOrder

Material numbers can be stored with leading zeros (000000000000100123); both forms are tried. Part cost is
not offered: SAP keeps it in product costing, which needs a different API and authorisation.
"""

import httpx

from app.erp.base import READ_ONLY_HINT, ConnectionTest, ErpAdapter, ERPUnavailable
from app.erp.http import HttpSource, day, num, odata_quote, pick
from app.erp.models import (Bom, BomLine, Item, MaterialNeed, OrderLine, Price, PurchaseOrder, SalesOrder,
                            StockLine, WorkOrder)

ROOT = "/sap/opu/odata/sap/"
PO_STATUS = {"01": "in preparation", "02": "active", "03": "in approval", "05": "released", "08": "rejected"}
SO_STATUS = {"A": "not yet processed", "B": "partly processed", "C": "completed"}


def _results(body) -> list[dict]:
    d = (body or {}).get("d", {})
    return d.get("results", []) if isinstance(d, dict) and "results" in d else ([d] if d else [])


def _nested(row: dict, name: str) -> list[dict]:
    value = row.get(name) or {}
    return value.get("results", []) if isinstance(value, dict) else []


class SapS4Adapter(ErpAdapter):
    provider = "sap_s4hana"
    label = "SAP S/4HANA"
    capabilities = frozenset({"stock", "purchase_orders", "work_orders", "bom", "item_prices", "sales_orders"})

    def __init__(self, source, sap_client: str = "", plant: str = ""):
        self.src = source
        self.client = sap_client
        self.plant = plant
        self._materials: dict[str, str | None] = {}

    def _get(self, path: str, **query) -> list[dict]:
        params = {"$format": "json", **{f"${k}": v for k, v in query.items()}}
        if self.client:
            params["sap-client"] = self.client
        return _results(self.src.call("GET", ROOT + path, params=params))

    def _product(self, code: str) -> dict | None:
        candidates = [code] + ([code.zfill(18), code.zfill(40)] if code.isdigit() else [])
        for material in candidates:
            rows = self._get("API_PRODUCT_SRV/A_Product", filter=f"Product eq {odata_quote(material)}",
                             expand="to_Description", top="1")
            if rows:
                return rows[0]
        return None

    def _material(self, code: str) -> str | None:
        if code not in self._materials:
            p = self._product(code)
            self._materials[code] = p.get("Product") if p else None
        return self._materials[code]

    def item(self, code):
        p = self._product(code)
        if not p:
            return None
        texts = _nested(p, "to_Description")
        name = next((t.get("ProductDescription") for t in texts if t.get("Language") == "EN"),
                    texts[0].get("ProductDescription") if texts else code)
        return Item(code, name or code, p.get("BaseUnit", ""))

    def stock(self, code):
        material = self._material(code)
        if not material:
            return []
        flt = f"Material eq {odata_quote(material)} and InventoryStockType eq '01'"
        if self.plant:
            flt += f" and Plant eq {odata_quote(self.plant)}"
        lines: dict[str, StockLine] = {}
        for row in self._get("API_MATERIAL_STOCK_SRV/A_MatlStkInAcctMod", filter=flt, top="200"):
            where = f"Plant {row.get('Plant', '')}" + (f" / {row['StorageLocation']}" if row.get("StorageLocation") else "")
            lines.setdefault(where, StockLine(where, 0)).on_hand += num(row.get("MatlWrhsStkQtyInMatlBaseUnit"))
        return list(lines.values())

    def _po(self, header: dict, items: list[dict]) -> PurchaseOrder:
        ordered = sum(num(i.get("OrderQuantity")) for i in items)
        received, due = 0.0, []
        out = []
        for i in items:
            schedule = _nested(i, "to_ScheduleLine")
            got = sum(num(s.get("RoughGoodsReceiptQty")) for s in schedule)
            received += got
            due += [day(s.get("ScheduleLineDeliveryDate")) for s in schedule if s.get("ScheduleLineDeliveryDate")]
            per = num(i.get("NetPriceQuantity")) or 1
            out.append(OrderLine(i.get("Material", ""), num(i.get("OrderQuantity")),
                                 round(num(i.get("NetPriceAmount")) / per, 4), got))
        status = PO_STATUS.get(header.get("PurchasingProcessingStatus", ""), header.get("PurchasingProcessingStatus") or "open")
        return PurchaseOrder(number=header.get("PurchaseOrder", ""), supplier=header.get("Supplier", ""),
                             ordered_on=day(header.get("PurchaseOrderDate")), due_on=min(due) if due else None,
                             status=status, received_pct=100 * received / ordered if ordered else 0, lines=out)

    def purchase_order(self, number):
        rows = self._get(f"API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder({odata_quote(number)})",
                         expand="to_PurchaseOrderItem/to_ScheduleLine")
        return self._po(rows[0], _nested(rows[0], "to_PurchaseOrderItem")) if rows else None

    def purchase_orders_for_item(self, code):
        material = self._material(code)
        if not material:
            return []
        items = self._get("API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrderItem",
                          filter=f"Material eq {odata_quote(material)} and IsCompletelyDelivered eq false "
                                 "and PurchasingDocumentDeletionCode eq ''",
                          expand="to_ScheduleLine", top="50")
        numbers = list(dict.fromkeys(i.get("PurchaseOrder") for i in items if i.get("PurchaseOrder")))[:5]
        result = []
        for number in numbers:
            header = self._get(f"API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder({odata_quote(number)})")
            if header:
                result.append(self._po(header[0], [i for i in items if i.get("PurchaseOrder") == number]))
        return sorted(result, key=lambda po: po.due_on or "9999")

    def work_orders(self, code):
        material = self._material(code)
        if not material:
            return []
        orders = self._get("API_PRODUCTION_ORDER_2_SRV/A_ProductionOrder_2",
                           filter=f"Material eq {odata_quote(material)} and OrderIsTechnicallyCompleted eq false",
                           expand="to_ProductionOrderComponent", top="5")
        result = []
        for o in orders:
            needs = []
            for c in _nested(o, "to_ProductionOrderComponent")[:15]:
                comp = c.get("Material", "")
                available = sum(s.on_hand for s in self.stock(comp)) if comp else 0
                needs.append(MaterialNeed(comp, num(c.get("RequiredQuantity")) - num(c.get("WithdrawnQuantity")), available))
            released = o.get("OrderIsReleased") in (True, "X", "true")
            result.append(WorkOrder(number=o.get("ManufacturingOrder", ""), item_code=code,
                                    qty=num(pick(o, "MfgOrderPlannedTotalQty", "TotalQuantity")),
                                    start_on=day(o.get("MfgOrderPlannedStartDate")),
                                    status="released" if released else "created", materials=needs))
        return result

    def bom(self, code):
        material = self._material(code)
        if not material:
            return None
        boms = self._get("API_BILL_OF_MATERIAL_SRV;v=0002/MaterialBOM", filter=f"Material eq {odata_quote(material)}",
                         expand="to_BillOfMaterialItem", top="1")
        if not boms:
            return None
        b = boms[0]
        per = num(b.get("BOMHeaderQuantityInBaseUnit")) or 1
        return Bom(number=b.get("BillOfMaterial", ""), item_code=code,
                   lines=[BomLine(i.get("BillOfMaterialComponent", ""), num(i.get("BillOfMaterialItemQuantity")) / per)
                          for i in _nested(b, "to_BillOfMaterialItem")])

    def item_prices(self, code):
        material = self._material(code)
        if not material:
            return []
        records = self._get("API_INFORECORD_PROCESS_SRV/A_PurchasingInfoRecord",
                            filter=f"Material eq {odata_quote(material)}", expand="to_PurgInfoRecdOrgPlantData",
                            top="10")
        prices = []
        for r in records:
            for org in _nested(r, "to_PurgInfoRecdOrgPlantData")[:3]:
                per = num(org.get("MaterialPriceUnitQty")) or 1
                prices.append(Price("Purchasing info record", round(num(org.get("NetPriceAmount")) / per, 4),
                                    org.get("Currency") or "MYR", r.get("Supplier")))
        return prices

    def sales_orders(self, code):
        material = self._material(code)
        if not material:
            return []
        items = self._get("API_SALES_ORDER_SRV/A_SalesOrderItem",
                          filter=f"Material eq {odata_quote(material)} and SDProcessStatus ne 'C'", top="50")
        numbers = list(dict.fromkeys(i.get("SalesOrder") for i in items if i.get("SalesOrder")))[:5]
        result = []
        for number in numbers:
            header = self._get(f"API_SALES_ORDER_SRV/A_SalesOrder({odata_quote(number)})")
            if not header:
                continue
            h = header[0]
            result.append(SalesOrder(number=number, customer=h.get("SoldToParty", ""),
                                     deliver_by=day(h.get("RequestedDeliveryDate")),
                                     status=SO_STATUS.get(h.get("OverallSDProcessStatus", ""), "open"),
                                     lines=[OrderLine(code, num(i.get("RequestedQuantity")))
                                            for i in items if i.get("SalesOrder") == number]))
        return result

    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        try:
            rows = self._get("API_PRODUCT_SRV/A_Product", top="1")
            result.add("Login and read products", True, "found products" if rows else "no products visible")
        except ERPUnavailable as error:
            result.add("Login and read products", False, f"SAP did not accept the login or did not answer ({error})")
            return result
        for service, entity, what in (("API_MATERIAL_STOCK_SRV", "A_MatlStkInAcctMod", "stock"),
                                      ("API_PURCHASEORDER_PROCESS_SRV", "A_PurchaseOrder", "purchase orders"),
                                      ("API_SALES_ORDER_SRV", "A_SalesOrder", "sales orders")):
            try:
                self._get(f"{service}/{entity}", top="1")
            except ERPUnavailable:
                result.warn(what.capitalize(), f"{service} is not released for this user: {what} questions will go to people")
        result.warn("Read-only", READ_ONLY_HINT)
        return result


def from_settings(values: dict, secrets: dict) -> SapS4Adapter:
    source = HttpSource(values["base_url"], headers={"Accept": "application/json"},
                        auth=httpx.BasicAuth(values["username"], secrets["password"]))
    return SapS4Adapter(source, values.get("sap_client", ""), values.get("plant", ""))
