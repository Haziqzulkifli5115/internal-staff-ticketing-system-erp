"""Every ERP adapter, tested with recorded replies in that ERP's own format (no real ERP needed).

What is checked for each: the right call is made, the reply is translated into the common format
(app/erp/models.py), and the connection test reports sensibly. These tests do not prove that a particular
customer's ERP answers exactly like this; that is the one check left for when a customer connects one.

Run from the backend folder:  python -m pytest -v tests/test_erp_adapters.py
"""

import json
import os
import time
from datetime import UTC, datetime

import httpx
import pytest

from app.ai.llm import ErpLookup
from app.erp import registry, tools
from app.erp.autocount import AutoCountAdapter
from app.erp.base import ERPUnavailable, NotSupported
from app.erp.dynamics_bc import DynamicsBCAdapter
from app.erp.file_import import FileImportAdapter
from app.erp.generic_rest import GenericRestAdapter, dig
from app.erp.odoo import OdooAdapter
from app.erp.sap_b1 import SapB1Adapter
from app.erp.sap_s4hana import SapS4Adapter
from app.erp.sql_account import SigV4, SqlAccountAdapter


class Recorded:
    """Stands in for HttpSource: answers each call with `handler(method, path, params, body)`."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[tuple] = []
        self.headers: dict = {}

    def set_header(self, name, value):
        self.headers[name] = value

    def call(self, method, path, params=None, json_body=None, cache=True, ok_404=True):
        self.calls.append((method, path, params, json_body))
        answer = self.handler(method, path, params or {}, json_body or {})
        if isinstance(answer, Exception):
            raise answer
        return answer


# ---------------------------------------------------------------- Odoo (JSON-2)

ODOO = {
    "product.product": [{"id": 7, "default_code": "RM-FST-M10B", "name": "Hex bolt M10", "uom_id": [1, "Units"],
                         "product_tmpl_id": [70, "Hex bolt M10"], "list_price": 0.55, "standard_price": 0.30,
                         "qty_available": 900}],
    "stock.quant": [{"location_id": [8, "WH/Stock"], "quantity": 600, "reserved_quantity": 100},
                    {"location_id": [8, "WH/Stock"], "quantity": 300, "reserved_quantity": 0}],
    "purchase.order.line": [{"order_id": [3, "P00003"], "product_id": [7, "[RM-FST-M10B] Hex bolt M10"],
                             "product_qty": 5000, "qty_received": 2000, "price_unit": 0.31}],
    "purchase.order": [{"id": 3, "name": "P00003", "partner_id": [9, "Fastenex"], "date_order": "2026-12-01 08:00:00",
                        "date_planned": "2026-12-20 08:00:00", "state": "purchase"}],
    "mrp.production": [{"id": 5, "name": "WH/MO/00005", "product_qty": 100, "date_start": "2026-12-16 07:00:00",
                        "state": "confirmed"}],
    "stock.move": [{"product_id": [7, "[RM-FST-M10B] Hex bolt M10"], "product_uom_qty": 1200}],
    "mrp.bom": [{"id": 2, "code": "BOM-BRK", "product_qty": 10}],
    "mrp.bom.line": [{"product_id": [7, "[RM-FST-M10B] Hex bolt M10"], "product_qty": 20}],
    "product.supplierinfo": [{"partner_id": [9, "Fastenex"], "price": 0.31, "currency_id": [17, "MYR"]}],
    "sale.order.line": [{"order_id": [4, "S00004"], "product_uom_qty": 50, "price_unit": 0.6}],
    "sale.order": [{"id": 4, "name": "S00004", "partner_id": [11, "Nusantara Motors"],
                    "commitment_date": "2026-12-28 00:00:00", "state": "sale"}],
}


def odoo(write_allowed=False):
    def handler(method, path, params, body):
        model, verb = path.removeprefix("/json/2/").split("/")
        if verb == "has_access":
            return write_allowed
        return ODOO.get(model, [])
    return OdooAdapter(Recorded(handler))


def test_odoo_translates_products_stock_and_orders():
    erp = odoo()
    assert erp.item("RM-FST-M10B").name == "Hex bolt M10" and erp.item("RM-FST-M10B").uom == "Units"
    stock = erp.stock("RM-FST-M10B")
    assert len(stock) == 1 and stock[0].warehouse == "WH/Stock" and stock[0].on_hand == 900 and stock[0].reserved == 100
    po = erp.purchase_orders_for_item("RM-FST-M10B")[0]
    assert (po.number, po.supplier, po.due_on, po.status) == ("P00003", "Fastenex", "2026-12-20", "confirmed")
    assert po.received_pct == 40 and po.lines[0].item_code == "RM-FST-M10B" and po.lines[0].rate == 0.31
    so = erp.sales_orders("RM-FST-M10B")[0]
    assert (so.customer, so.deliver_by, so.lines[0].qty) == ("Nusantara Motors", "2026-12-28", 50)


def test_odoo_bom_is_per_piece_and_costed_from_component_cost():
    bom = odoo().bom("RM-FST-M10B")
    assert bom.lines[0].qty == 2                      # 20 for a batch of 10
    assert bom.material_cost == pytest.approx(0.6)    # 2 x 0.30


def test_odoo_work_orders_and_prices():
    erp = odoo()
    wo = erp.work_orders("RM-FST-M10B")[0]
    assert wo.number == "WH/MO/00005" and wo.materials[0].required == 1200 and wo.materials[0].available == 900
    prices = erp.item_prices("RM-FST-M10B")
    assert [(p.price_list, p.amount) for p in prices] == [("Vendor price", 0.31), ("Sales price", 0.55)]


def test_odoo_connection_test_catches_a_key_that_can_write():
    assert odoo(write_allowed=False).test_connection().ok
    assert not odoo(write_allowed=True).test_connection().ok


# ---------------------------------------------------------------- SAP S/4HANA (OData V2)

def s4_handler(method, path, params, body):
    flt = params.get("$filter", "")
    if path.endswith("A_Product"):
        if "'000000000000100123'" in flt or "'RM-1'" in flt or not flt:
            product = "000000000000100123" if "1001" in flt else "RM-1"
            return {"d": {"results": [{"Product": product, "BaseUnit": "PC", "to_Description": {"results": [
                {"Language": "DE", "ProductDescription": "Schraube"}, {"Language": "EN", "ProductDescription": "Bolt"}]}}]}}
        return {"d": {"results": []}}
    if path.endswith("A_MatlStkInAcctMod"):
        return {"d": {"results": [{"Plant": "1010", "StorageLocation": "101A", "MatlWrhsStkQtyInMatlBaseUnit": "250"},
                                  {"Plant": "1010", "StorageLocation": "101A", "MatlWrhsStkQtyInMatlBaseUnit": "50"}]}}
    if path.endswith("A_PurchaseOrderItem"):
        return {"d": {"results": [{"PurchaseOrder": "4500000001", "Material": "RM-1", "OrderQuantity": "1000",
                                   "NetPriceAmount": "31", "NetPriceQuantity": "100", "to_ScheduleLine": {"results": [
                                       {"ScheduleLineDeliveryDate": "/Date(1766188800000)/", "RoughGoodsReceiptQty": "400"}]}}]}}
    if "A_PurchaseOrder(" in path:
        return {"d": {"PurchaseOrder": "4500000001", "Supplier": "17300001", "PurchaseOrderDate": "/Date(1764547200000)/",
                      "PurchasingProcessingStatus": "05"}}
    if path.endswith("MaterialBOM"):
        return {"d": {"results": [{"BillOfMaterial": "00000042", "BOMHeaderQuantityInBaseUnit": "1",
                                   "to_BillOfMaterialItem": {"results": [
                                       {"BillOfMaterialComponent": "RM-2", "BillOfMaterialItemQuantity": "1.4"}]}}]}}
    if path.endswith("A_PurchasingInfoRecord"):
        return {"d": {"results": [{"Supplier": "17300001", "to_PurgInfoRecdOrgPlantData": {"results": [
            {"NetPriceAmount": "31", "MaterialPriceUnitQty": "100", "Currency": "MYR"}]}}]}}
    return {"d": {"results": []}}


def test_sap_s4_translates_products_stock_and_purchase_orders():
    src = Recorded(s4_handler)
    erp = SapS4Adapter(src, sap_client="100", plant="1010")
    assert erp.item("RM-1").name == "Bolt"                              # the English description
    assert erp.stock("RM-1")[0].on_hand == 300 and erp.stock("RM-1")[0].warehouse == "Plant 1010 / 101A"
    assert any("Plant eq '1010'" in (c[2] or {}).get("$filter", "") for c in src.calls)
    assert all((c[2] or {}).get("sap-client") == "100" for c in src.calls)
    po = erp.purchase_orders_for_item("RM-1")[0]
    assert (po.number, po.due_on, po.status, po.received_pct) == ("4500000001", "2025-12-20", "released", 40)
    assert po.lines[0].rate == 0.31                                     # 31 per 100 pieces
    assert erp.item_prices("RM-1")[0].amount == 0.31
    assert erp.bom("RM-1").lines[0].qty == 1.4


def test_sap_s4_finds_numeric_material_numbers_stored_with_leading_zeros():
    erp = SapS4Adapter(Recorded(s4_handler))
    assert erp.item("100123") is not None
    assert erp._material("100123") == "000000000000100123"


def test_sap_s4_escapes_quotes_in_codes():
    src = Recorded(s4_handler)
    SapS4Adapter(src).item("A'B")
    assert "'A''B'" in src.calls[0][2]["$filter"]


# ---------------------------------------------------------------- SAP Business One (Service Layer)

def b1(any_filter_supported=True, expire_once=False):
    state = {"logins": 0, "expired": expire_once}

    def handler(method, path, params, body):
        if path.endswith("/Login"):
            state["logins"] += 1
            return {"SessionId": "abc"}
        if state["expired"]:
            state["expired"] = False
            return ERPUnavailable("HTTP 401")
        if path.startswith("/b1s/v2/Items("):
            return {"ItemCode": "A1", "ItemName": "Bracket", "InventoryUOM": "PCS",
                    "ItemWarehouseInfoCollection": [{"WarehouseCode": "01", "InStock": 120, "Committed": 20, "Ordered": 300},
                                                    {"WarehouseCode": "02", "InStock": 0, "Committed": 0, "Ordered": 0}],
                    "ItemPrices": [{"PriceList": 1, "Price": 12.5, "Currency": "MYR"}, {"PriceList": 2, "Price": 0}]}
        if path.endswith("PriceLists"):
            return {"value": [{"PriceListNo": 1, "PriceListName": "Base Price"}]}
        if path.endswith("PurchaseOrders"):
            if "any(" in params.get("$filter", "") and not any_filter_supported:
                return ERPUnavailable("HTTP 400")
            return {"value": [{"DocNum": 812, "CardName": "Lembah Steel", "DocDate": "2026-12-01", "DocDueDate": "2026-12-18",
                               "DocumentStatus": "bost_Open", "DocumentLines": [
                                   {"ItemCode": "A1", "Quantity": 100, "Price": 4.2, "RemainingOpenQuantity": 25}]}]}
        if path.startswith("/b1s/v2/ProductTrees("):
            return {"TreeCode": "A1", "Quantity": 2, "ProductTreeLines": [{"ItemCode": "S1", "Quantity": 3, "Price": 4}]}
        return {"value": []}
    return SapB1Adapter(Recorded(handler), "SBODEMO", "manager", "pw"), state


def test_sap_b1_logs_in_and_translates_documents():
    erp, state = b1()
    assert erp.item("A1").name == "Bracket" and state["logins"] == 1
    stock = erp.stock("A1")
    assert len(stock) == 1 and (stock[0].on_hand, stock[0].reserved, stock[0].on_order) == (120, 20, 300)
    po = erp.purchase_orders_for_item("A1")[0]
    assert (po.number, po.supplier, po.due_on, po.received_pct) == ("812", "Lembah Steel", "2026-12-18", 75)
    assert [(p.price_list, p.amount) for p in erp.item_prices("A1")] == [("Base Price", 12.5)]
    bom = erp.bom("A1")
    assert bom.lines[0].qty == 1.5 and bom.material_cost == 6.0


def test_sap_b1_logs_in_again_when_the_session_expired():
    erp, state = b1(expire_once=True)
    erp.logged_in = True
    assert erp.item("A1") is not None and state["logins"] == 1


def test_sap_b1_falls_back_when_the_any_filter_is_not_supported():
    erp, _ = b1(any_filter_supported=False)
    assert erp.purchase_orders_for_item("A1")[0].number == "812"


# ---------------------------------------------------------------- Dynamics 365 Business Central

def bc_handler(method, path, params, body):
    if path == "/companies":
        return {"value": [{"id": "c0ffee", "name": "Tekmotif"}]}
    if path.endswith("/items"):
        return {"value": [{"id": "i1", "number": "1896-S", "displayName": "Bracket", "baseUnitOfMeasureCode": "PCS",
                           "inventory": 42, "unitPrice": 9.5, "unitCost": 6.1}]}
    if path.endswith("/purchaseOrders"):
        return {"value": [
            {"number": "106001", "vendorName": "Fabrikam", "orderDate": "2026-12-02", "status": "Open",
             "requestedReceiptDate": "2026-12-19",
             "purchaseOrderLines": [{"lineType": "Item", "lineObjectNumber": "1896-S", "quantity": 10,
                                     "receivedQuantity": 5, "directUnitCost": 6}]},
            {"number": "106002", "vendorName": "Other", "purchaseOrderLines": [{"lineObjectNumber": "X", "quantity": 1}]}]}
    if path.endswith("/salesOrders"):
        return {"value": [{"number": "S-1", "customerName": "Adatum", "requestedDeliveryDate": "2026-12-30",
                           "status": "Open", "salesOrderLines": [{"lineObjectNumber": "1896-S", "quantity": 3, "unitPrice": 9.5}]}]}
    return {"value": []}


def test_dynamics_bc_signs_in_and_translates():
    src = Recorded(bc_handler)
    erp = DynamicsBCAdapter(src, lambda: "token-1", "Tekmotif")
    assert erp.stock("1896-S")[0].on_hand == 42
    assert src.headers["Authorization"] == "Bearer token-1"
    assert any(c[1].startswith("/companies(c0ffee)/items") for c in src.calls)
    pos = erp.purchase_orders_for_item("1896-S")
    assert len(pos) == 1 and (pos[0].supplier, pos[0].received_pct) == ("Fabrikam", 50)
    assert [p.price_list for p in erp.item_prices("1896-S")] == ["Unit cost", "Unit price"]
    assert erp.sales_orders("1896-S")[0].customer == "Adatum"
    assert "work_orders" not in erp.capabilities


def test_dynamics_bc_rejects_odd_tenant_names():
    from app.erp.dynamics_bc import from_settings
    with pytest.raises(ValueError):
        from_settings({"tenant_id": "../evil", "environment": "production", "company_name": "x", "client_id": "y"},
                      {"client_secret": "z"})


# ---------------------------------------------------------------- AutoCount (AOTG)

def aotg():
    def handler(method, path, params, body):
        if path.endswith("TokenAuth/Authenticate"):
            assert body == {"UserName": "u@x.my", "Password": "pw", "ApiKey": "book-key"}
            return {"result": {"accessToken": "SAMc13a36d2"}, "success": True}
        if path.startswith("/api/public/v1/StockItem/"):
            return {"result": {"ItemCode": "FG-1", "Description": "Bracket", "BaseUOM": "UNIT",
                               "StandardCost": 7.2, "Price": 12}}
        if path.startswith("/stock/"):
            return {"result": [{"Location": "HQ", "BalQty": 80}]}
        return None
    return AutoCountAdapter(Recorded(handler), "u@x.my", "pw", "book-key",
                            {"item": "/api/public/v1/StockItem/{code}", "stock": "/stock/{code}"})


def test_autocount_logs_in_with_the_book_key_and_reads():
    erp = aotg()
    assert erp.item("FG-1").name == "Bracket"
    assert erp.src.headers["SOTC_AUTH"] == "SAMc13a36d2"
    assert erp.stock("FG-1")[0].on_hand == 80
    assert [p.amount for p in erp.item_prices("FG-1")] == [7.2, 12]
    assert erp.capabilities == {"stock", "item_prices"}     # no path set for orders


def test_autocount_paths_must_stay_on_the_aotg_server():
    from app.erp.autocount import from_settings
    with pytest.raises(ValueError):
        from_settings({"base_url": "https://aotg", "username": "u", "path_item": "https://evil/{code}"},
                      {"password": "p", "book_api_key": "k"})


# ---------------------------------------------------------------- SQL Account (SigV4)

def test_sigv4_matches_the_aws_test_suite():
    """AWS SigV4 test suite case get-vanilla: a known request must give the known signature."""
    request = httpx.Request("GET", "https://example.amazonaws.com/")
    SigV4("AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY", "us-east-1", "service")(
        request, now=datetime(2015, 8, 30, 12, 36, 0, tzinfo=UTC))
    assert request.headers["Authorization"].endswith(
        "Signature=5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31")
    assert request.headers["x-amz-date"] == "20150830T123600Z"


def test_sql_account_reads_prices_and_refuses_to_guess_stock():
    def handler(method, path, params, body):
        return {"data": [{"code": "FG-1", "description": "Bracket", "refcost": 7.2, "refprice": 12,
                          "sdsuom": [{"uom": "BOX", "refprice": 110}]}]}
    erp = SqlAccountAdapter(Recorded(handler))
    assert erp.item("FG-1").name == "Bracket"
    assert [p.price_list for p in erp.item_prices("FG-1")] == ["Reference cost", "Reference price", "Price per BOX"]
    with pytest.raises(NotSupported):      # no balance in the reply: never answer "0 in stock"
        erp.stock("FG-1")


# ---------------------------------------------------------------- generic REST

MAPPING = {
    "item": {"path": "/items/{code}", "list": "", "fields": {"code": "sku", "name": "title", "uom": "unit"}},
    "stock": {"path": "/stock?item={code}", "list": "data", "fields": {"warehouse": "loc", "on_hand": "qty"}},
    "purchase_orders": {"path": "/po?item={code}", "list": "data",
                        "fields": {"number": "po", "supplier": "vendor.name", "due_on": "eta", "qty": "qty",
                                   "received_qty": "got"}},
}


def test_generic_rest_follows_the_mapping():
    def handler(method, path, params, body):
        if path.startswith("/items/"):
            return {"sku": "FG-1", "title": "Bracket", "unit": "pc"}
        if path.startswith("/stock"):
            return {"data": [{"loc": "A", "qty": 5}]}
        return {"data": [{"po": "P1", "vendor": {"name": "V"}, "eta": "2026-12-20", "qty": 10, "got": 0},
                         {"po": "P1", "vendor": {"name": "V"}, "eta": "2026-12-20", "qty": 10, "got": 10}]}
    erp = GenericRestAdapter(Recorded(handler), MAPPING)
    assert erp.capabilities == {"stock", "purchase_orders"}
    assert erp.item("FG-1").name == "Bracket" and erp.stock("FG-1")[0].on_hand == 5
    po = erp.purchase_orders_for_item("FG-1")
    assert len(po) == 1 and po[0].supplier == "V" and po[0].received_pct == 50
    assert dig({"a": [{"b": 3}]}, "a.0.b") == 3


@pytest.mark.parametrize("path", ["https://evil.example/items", "/../admin", "items/{code}"])
def test_generic_rest_paths_must_stay_on_the_api(path):
    with pytest.raises(ValueError):
        GenericRestAdapter(Recorded(lambda *a: None), {"item": {"path": path, "fields": {}}})


# ---------------------------------------------------------------- file import

def write_csv(folder, name, header, rows):
    (folder / name).write_text("\n".join([header] + rows) + "\n", encoding="utf-8")


def test_file_import_reads_csv_files_and_says_how_old_they_are(tmp_path, monkeypatch):
    write_csv(tmp_path, "items.csv", "code,name,uom", ["FG-1,Bracket,pc"])
    write_csv(tmp_path, "stock.csv", "item_code,warehouse,on_hand,reserved,on_order", ["FG-1,Main,40,5,100"])
    write_csv(tmp_path, "purchase_orders.csv", "number,supplier,ordered_on,due_on,status,item_code,qty,rate,received_qty",
              ["PO-9,Lembah,2026-12-01,2026-12-20,open,FG-1,100,4.2,25"])
    erp = FileImportAdapter(tmp_path)
    assert erp.capabilities == {"stock", "purchase_orders"} and erp.as_of
    assert erp.stock("FG-1")[0].on_hand == 40
    assert erp.purchase_order("PO-9").received_pct == 25
    monkeypatch.setattr(tools, "get_erp", lambda: erp)
    facts = tools.run_lookups([ErpLookup(tool="stock", item_code="FG-1", document_no=None)], "staff", "PRD").facts
    assert "ERP data as of" in facts[0].text


def test_file_import_treats_old_files_as_unavailable(tmp_path):
    write_csv(tmp_path, "items.csv", "code,name,uom", ["FG-1,Bracket,pc"])
    old = time.time() - 3 * 86400
    os.utime(tmp_path / "items.csv", (old, old))
    with pytest.raises(ERPUnavailable):
        FileImportAdapter(tmp_path, max_age_hours=24).item("FG-1")


# ---------------------------------------------------------------- the settings each ERP needs

def test_every_erp_in_the_list_can_be_built_from_its_settings(tmp_path, monkeypatch):
    sample = {"url": "https://erp.example.com", "text": "x", "secret": "s", "number": "24", "checkbox": "false",
              "textarea": json.dumps(MAPPING)}
    for spec in registry.PROVIDERS:
        values = {f["name"]: f["default"] or sample[f["kind"]] for f in spec["fields"] if f["kind"] != "secret"}
        values = {k: ("/api/{code}" if k.startswith("path_") else v) for k, v in values.items()}
        if spec["code"] == "dynamics_bc":
            values["tenant_id"] = "tekmotif.onmicrosoft.com"
        secrets = {f["name"]: "s" for f in spec["fields"] if f["kind"] == "secret"}
        cfg = registry.merge(spec["code"], values, secrets, registry.ConnectionSettings("none"))
        adapter = registry.build_adapter(cfg)
        assert adapter is not None, spec["code"]


def test_settings_are_checked_and_secrets_kept():
    current = registry.ConnectionSettings("odoo", {"base_url": "https://o.example"}, {"api_key": "old-key"})
    cfg = registry.merge("odoo", {"base_url": "https://o2.example/"}, {}, current)
    assert cfg.values["base_url"] == "https://o2.example" and cfg.secrets == {"api_key": "old-key"}
    assert cfg.values["currency"] == "MYR"                                    # the default
    with pytest.raises(ValueError, match="Not a setting"):
        registry.merge("odoo", {"password": "x"}, {}, current)
    with pytest.raises(ValueError, match="Fill in"):
        registry.merge("sap_b1", {"base_url": "https://b1:50000"}, {}, current)
    with pytest.raises(ValueError, match="web address"):
        registry.merge("odoo", {"base_url": "ftp://x"}, {"api_key": "k"}, current)
    with pytest.raises(ValueError, match="not valid JSON"):
        registry.merge("generic_rest", {"base_url": "https://g.example", "mapping": "{oops"}, {}, current)


def test_a_lookup_the_erp_cannot_answer_goes_to_people(monkeypatch):
    erp = aotg()
    monkeypatch.setattr(tools, "get_erp", lambda: erp)
    result = tools.run_lookups([ErpLookup(tool="purchase_orders", item_code=None, document_no="PO-1")], "staff", "PRD")
    assert result.facts == [] and result.not_connected


def test_in_docker_an_erp_on_localhost_is_reached_on_the_host(monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "localhost_alias", "host.docker.internal")
    assert registry._reachable({"base_url": "http://localhost:8090"})["base_url"] == "http://host.docker.internal:8090"
    assert registry._reachable({"base_url": "https://erp.example.com"})["base_url"] == "https://erp.example.com"
