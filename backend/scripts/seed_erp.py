"""Load the Tekmotif mock data into ERPNext and create PartsDesk's read-only ERP login.

Before running:
  1. docker compose -f docker-compose.erp.yml up -d   (wait until http://localhost:8090 shows the login page)
  2. Log in as Administrator and finish the setup wizard (see README, Step 2)

Run from the backend folder with the virtual environment active:
    python scripts/seed_erp.py

Safe to run again: anything that already exists is skipped.
"""

import json
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env"
DATA_FILE = ROOT / "data" / "erp" / "tekmotif_erp_data.json"
load_dotenv(ENV_FILE)

ERP_URL = os.environ.get("ERP_URL", "http://localhost:8090").rstrip("/")
SEED_MARK = "PartsDesk mock data"
READ_ROLE = "PartsDesk Read Only"
API_USER = "partsdesk.api@tekmotif.test"
# What PartsDesk may read. Child tables (e.g. Purchase Order Item) come with their parent document.
READ_DOCTYPES = [
    "Company", "Item", "Item Group", "UOM", "Item Price", "Price List", "Warehouse", "Bin",
    "Supplier", "Supplier Group", "Customer", "Purchase Order", "Purchase Receipt",
    "Sales Order", "BOM", "Work Order",
]


class ERPError(RuntimeError):
    pass


def frappe_message(resp: httpx.Response) -> str:
    """Turn a Frappe error response into a short readable message."""
    try:
        body = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}: {resp.text[:200]}"
    msgs = body.get("_server_messages")
    if msgs:
        try:
            texts = [json.loads(m).get("message", m) for m in json.loads(msgs)]
            return re.sub(r"<[^>]+>", "", " | ".join(texts))
        except (ValueError, AttributeError):
            pass
    return f"HTTP {resp.status_code}: {body.get('exception') or body.get('exc_type') or body}"


class ERP:
    def __init__(self, url: str):
        self.http = httpx.Client(base_url=url, timeout=60, follow_redirects=True)

    def login(self, user: str, password: str) -> None:
        resp = self.http.post("/api/method/login", json={"usr": user, "pwd": password})
        if resp.status_code != 200:
            raise ERPError(f"Login as {user} failed: {frappe_message(resp)}")

    def _check(self, resp: httpx.Response) -> dict:
        if resp.status_code >= 400:
            raise ERPError(frappe_message(resp))
        return resp.json()

    def get_list(self, doctype: str, filters=None, fields=None, limit: int = 0) -> list[dict]:
        params = {"limit_page_length": limit or 0}
        if filters:
            params["filters"] = json.dumps(filters)
        params["fields"] = json.dumps(fields or ["name"])
        return self._check(self.http.get(f"/api/resource/{doctype}", params=params))["data"]

    def get_doc(self, doctype: str, name: str) -> dict:
        return self._check(self.http.get(f"/api/resource/{doctype}/{name}"))["data"]

    def exists(self, doctype: str, name: str) -> bool:
        return self.http.get(f"/api/resource/{doctype}/{name}").status_code == 200

    def insert(self, doc: dict) -> dict:
        return self._check(self.http.post(f"/api/resource/{doc['doctype']}", json=doc))["data"]

    def call(self, method: str, **kwargs):
        return self._check(self.http.post(f"/api/method/{method}", json=kwargs)).get("message")


def day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


def step(title: str) -> None:
    print(f"\n== {title}")


# ---------------------------------------------------------------- master data

def pick_company(erp: ERP) -> dict:
    companies = erp.get_list("Company", fields=["name", "abbr", "default_currency"])
    if not companies:
        sys.exit("No company found. Log in to ERPNext as Administrator and finish the setup wizard first (README, Step 2).")
    wanted = os.environ.get("ERP_COMPANY", "")
    for c in companies:
        if (wanted and c["name"] == wanted) or (not wanted and "tekmotif" in c["name"].lower()):
            return c
    if len(companies) == 1:
        return companies[0]
    sys.exit(f"Several companies found ({', '.join(c['name'] for c in companies)}). Set ERP_COMPANY in .env.")


def ensure_warehouse(erp: ERP, label: str, abbr: str, company: str) -> str:
    name = f"{label} - {abbr}"
    if not erp.exists("Warehouse", name):
        erp.insert({"doctype": "Warehouse", "warehouse_name": label, "company": company,
                    "parent_warehouse": f"All Warehouses - {abbr}"})
        print(f"  created warehouse {name}")
    return name


def ensure_group(erp: ERP, doctype: str, field: str, name: str, parent: str) -> None:
    if not erp.exists(doctype, name):
        erp.insert({"doctype": doctype, field: name, f"parent_{field.replace('_name', '')}": parent, "is_group": 0})
        print(f"  created {doctype} {name}")


def seed_parties(erp: ERP, data: dict) -> None:
    step("Suppliers and customers")
    for s in data["suppliers"]:
        ensure_group(erp, "Supplier Group", "supplier_group_name", s["group"], "All Supplier Groups")
        if erp.exists("Supplier", s["name"]):
            continue
        erp.insert({"doctype": "Supplier", "supplier_name": s["name"], "supplier_group": s["group"],
                    "supplier_type": "Company", "country": "Malaysia", "supplier_details": s["supplies"]})
        print(f"  supplier {s['name']}")
    ensure_group(erp, "Customer Group", "customer_group_name", "Commercial", "All Customer Groups")
    for c in data["customers"]:
        if erp.exists("Customer", c["name"]):
            continue
        erp.insert({"doctype": "Customer", "customer_name": c["name"], "customer_type": "Company",
                    "customer_group": "Commercial", "territory": "All Territories"})
        print(f"  customer {c['name']}")


def seed_items(erp: ERP, data: dict, company: str, stores: str, fg_wh: str) -> None:
    step("Items")
    ensure_group(erp, "Item Group", "item_group_name", "Raw Material", "All Item Groups")
    ensure_group(erp, "Item Group", "item_group_name", "Products", "All Item Groups")
    for rm in data["raw_materials"]:
        if erp.exists("Item", rm["code"]):
            continue
        erp.insert({"doctype": "Item", "item_code": rm["code"], "item_name": rm["name"], "description": rm["name"],
                    "item_group": "Raw Material", "stock_uom": rm["uom"], "is_stock_item": 1,
                    "is_purchase_item": 1, "is_sales_item": 0, "include_item_in_manufacturing": 1,
                    "valuation_rate": rm["rate"],
                    "item_defaults": [{"company": company, "default_warehouse": stores,
                                       "default_supplier": rm["supplier"]}]})
        print(f"  raw material {rm['code']}  {rm['name']}")
    for fg in data["finished_goods"]:
        if erp.exists("Item", fg["code"]):
            continue
        erp.insert({"doctype": "Item", "item_code": fg["code"], "item_name": fg["name"], "description": fg["name"],
                    "item_group": "Products", "stock_uom": "Nos", "is_stock_item": 1,
                    "is_purchase_item": 0, "is_sales_item": 1,
                    "item_defaults": [{"company": company, "default_warehouse": fg_wh}]})
        print(f"  finished good {fg['code']}  {fg['name']}")


def seed_prices(erp: ERP, data: dict) -> None:
    step("Prices")
    existing = {(p["item_code"], p["price_list"], p.get("supplier") or "")
                for p in erp.get_list("Item Price", fields=["item_code", "price_list", "supplier"])}
    prices = []
    for rm in data["raw_materials"]:
        prices.append({"item_code": rm["code"], "price_list": "Standard Buying", "price_list_rate": rm["rate"]})
        prices.append({"item_code": rm["code"], "price_list": "Standard Buying", "price_list_rate": rm["rate"],
                       "supplier": rm["supplier"]})
    for fg in data["finished_goods"]:
        prices.append({"item_code": fg["code"], "price_list": "Standard Selling", "price_list_rate": fg["price"]})
    added = 0
    for p in prices:
        if (p["item_code"], p["price_list"], p.get("supplier", "")) in existing:
            continue
        erp.insert({"doctype": "Item Price", **p})
        added += 1
    print(f"  {added} prices added ({len(prices) - added} already there)")


# ---------------------------------------------------------------- stock and manufacturing

def seed_stock(erp: ERP, data: dict, company: str, stores: str, fg_wh: str) -> None:
    step("Opening stock")
    if erp.get_list("Stock Entry", filters=[["remarks", "=", SEED_MARK], ["docstatus", "=", 1]]):
        print("  already loaded")
        return
    # Finished goods are valued at roughly 60% of their selling price for the opening stock.
    items = [{"item_code": rm["code"], "qty": rm["stock"], "t_warehouse": stores, "basic_rate": rm["rate"]}
             for rm in data["raw_materials"]]
    items += [{"item_code": fg["code"], "qty": fg["stock"], "t_warehouse": fg_wh,
               "basic_rate": round(fg["price"] * 0.6, 2)} for fg in data["finished_goods"]]
    doc = erp.insert({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt",
                      "company": company, "posting_date": day(-30), "set_posting_time": 1,
                      "remarks": SEED_MARK, "items": items, "docstatus": 1})
    print(f"  {doc['name']}: {len(items)} items received")


def seed_boms(erp: ERP, data: dict, company: str) -> None:
    step("Bills of materials")
    for fg in data["finished_goods"]:
        if erp.get_list("BOM", filters=[["item", "=", fg["code"]], ["docstatus", "=", 1]]):
            continue
        doc = erp.insert({"doctype": "BOM", "item": fg["code"], "company": company, "quantity": 1,
                          "is_active": 1, "is_default": 1, "rm_cost_as_per": "Valuation Rate",
                          "items": [{"item_code": code, "qty": qty} for code, qty in fg["bom"]],
                          "docstatus": 1})
        print(f"  {doc['name']}")


# ---------------------------------------------------------------- transactions

def seed_purchase_orders(erp: ERP, data: dict, company: str, stores: str) -> None:
    step("Purchase orders")
    suppliers = sorted({po["supplier"] for po in data["purchase_orders"]})
    if erp.get_list("Purchase Order", filters=[["supplier", "in", suppliers], ["docstatus", "=", 1]]):
        print("  already loaded")
        return
    for po in data["purchase_orders"]:
        doc = erp.insert({
            "doctype": "Purchase Order", "supplier": po["supplier"], "company": company,
            "transaction_date": day(po["ordered"]), "schedule_date": day(po["due"]), "set_warehouse": stores,
            "items": [{"item_code": c, "qty": q, "rate": r, "schedule_date": day(po["due"]), "warehouse": stores}
                      for c, q, r in po["items"]],
            "docstatus": 1})
        line = f"  {doc['name']}  {po['supplier']}  due {day(po['due'])}"
        share = po.get("received")
        if share:
            receipt = erp.call("erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt",
                               source_name=doc["name"])
            for item in receipt["items"]:
                item["qty"] = round(item["qty"] * share, 3)
                item["received_qty"] = item["qty"]
            receipt["posting_date"] = day(po["due"])
            receipt["set_posting_time"] = 1
            receipt["docstatus"] = 1
            erp.insert(receipt)
            line += f"  (received {int(share * 100)}%)"
        print(line)


def seed_sales_orders(erp: ERP, data: dict, company: str, fg_wh: str) -> None:
    step("Sales orders")
    customers = sorted({so["customer"] for so in data["sales_orders"]})
    if erp.get_list("Sales Order", filters=[["customer", "in", customers], ["docstatus", "=", 1]]):
        print("  already loaded")
        return
    for so in data["sales_orders"]:
        doc = erp.insert({
            "doctype": "Sales Order", "customer": so["customer"], "company": company,
            "transaction_date": day(so["ordered"]), "delivery_date": day(so["due"]), "set_warehouse": fg_wh,
            "items": [{"item_code": c, "qty": q, "rate": r, "delivery_date": day(so["due"]), "warehouse": fg_wh}
                      for c, q, r in so["items"]],
            "docstatus": 1})
        print(f"  {doc['name']}  {so['customer']}  deliver {day(so['due'])}")


def seed_work_orders(erp: ERP, data: dict, company: str, stores: str, wip: str, fg_wh: str) -> None:
    step("Work orders")
    items = [wo["item"] for wo in data["work_orders"]]
    if erp.get_list("Work Order", filters=[["production_item", "in", items], ["docstatus", "=", 1]]):
        print("  already loaded")
        return
    for wo in data["work_orders"]:
        bom = erp.get_list("BOM", filters=[["item", "=", wo["item"]], ["is_default", "=", 1], ["docstatus", "=", 1]])
        if not bom:
            print(f"  skipped {wo['item']}: no BOM")
            continue
        doc = erp.insert({"doctype": "Work Order", "production_item": wo["item"], "bom_no": bom[0]["name"],
                          "qty": wo["qty"], "company": company, "source_warehouse": stores,
                          "wip_warehouse": wip, "fg_warehouse": fg_wh,
                          "planned_start_date": f"{day(wo['start'])} 08:00:00", "docstatus": 1})
        print(f"  {doc['name']}  {wo['qty']} x {wo['item']}  starts {day(wo['start'])}")


# ---------------------------------------------------------------- read-only access for PartsDesk

def ensure_read_only_user(erp: ERP) -> None:
    step("Read-only login for PartsDesk")
    if not erp.exists("Role", READ_ROLE):
        erp.insert({"doctype": "Role", "role_name": READ_ROLE, "desk_access": 1})
        print(f"  role {READ_ROLE}")
    have = {p["parent"] for p in erp.get_list("Custom DocPerm", filters=[["role", "=", READ_ROLE]],
                                              fields=["parent"])}
    for doctype in READ_DOCTYPES:
        if doctype in have:
            continue
        erp.call("frappe.core.page.permission_manager.permission_manager.add",
                 parent=doctype, role=READ_ROLE, permlevel=0)
        # Only read: switch everything else off in case the defaults gave more.
        for ptype, value in (("read", 1), ("write", 0), ("create", 0), ("delete", 0), ("submit", 0),
                             ("cancel", 0), ("amend", 0), ("export", 0), ("import", 0), ("share", 0)):
            try:
                erp.call("frappe.core.page.permission_manager.permission_manager.update",
                         doctype=doctype, role=READ_ROLE, permlevel=0, ptype=ptype, value=value)
            except ERPError:
                pass  # not every permission type applies to every document type
    print(f"  read access on {len(READ_DOCTYPES)} document types, nothing else")

    if not erp.exists("User", API_USER):
        erp.insert({"doctype": "User", "email": API_USER, "first_name": "PartsDesk API",
                    "user_type": "System User", "send_welcome_email": 0, "enabled": 1,
                    "roles": [{"role": READ_ROLE}]})
        print(f"  user {API_USER}")

    key, secret = os.environ.get("ERP_API_KEY", ""), os.environ.get("ERP_API_SECRET", "")
    if key and secret and keys_work(key, secret):
        print("  API key in .env works, kept it")
        return
    result = erp.call("frappe.core.doctype.user.user.generate_keys", user=API_USER) or {}
    secret = result.get("api_secret")
    key = result.get("api_key") or erp.get_doc("User", API_USER).get("api_key")
    if not (key and secret):
        raise ERPError("ERPNext did not return an API key and secret")
    write_env({"ERP_API_KEY": key, "ERP_API_SECRET": secret})
    print("  new API key and secret written to .env (ERP_API_KEY, ERP_API_SECRET)")


def keys_work(key: str, secret: str) -> bool:
    resp = httpx.get(f"{ERP_URL}/api/method/frappe.auth.get_logged_user",
                     headers={"Authorization": f"token {key}:{secret}"}, timeout=15)
    return resp.status_code == 200 and resp.json().get("message") == API_USER


def write_env(values: dict) -> None:
    text = ENV_FILE.read_text(encoding="utf-8")
    for name, value in values.items():
        line = f"{name}={value}"
        if re.search(rf"^{name}=.*$", text, flags=re.M):
            text = re.sub(rf"^{name}=.*$", line, text, flags=re.M)
        else:
            text = text.rstrip("\n") + f"\n{line}\n"
    ENV_FILE.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- main

def main() -> None:
    password = os.environ.get("ERP_ADMIN_PASSWORD")
    if not password:
        sys.exit(f"ERP_ADMIN_PASSWORD is not set in {ENV_FILE}")
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))

    erp = ERP(ERP_URL)
    try:
        erp.login("Administrator", password)
    except httpx.ConnectError:
        sys.exit(f"Cannot reach ERPNext at {ERP_URL}. Is it running? docker compose -f docker-compose.erp.yml ps")

    company = pick_company(erp)
    name, abbr = company["name"], company["abbr"]
    print(f"Company: {name} ({abbr}), currency {company['default_currency']}")
    stores = ensure_warehouse(erp, "Stores", abbr, name)
    wip = ensure_warehouse(erp, "Work In Progress", abbr, name)
    fg_wh = ensure_warehouse(erp, "Finished Goods", abbr, name)

    seed_parties(erp, data)
    seed_items(erp, data, name, stores, fg_wh)
    seed_prices(erp, data)
    seed_stock(erp, data, name, stores, fg_wh)
    seed_boms(erp, data, name)
    seed_purchase_orders(erp, data, name, stores)
    seed_sales_orders(erp, data, name, fg_wh)
    seed_work_orders(erp, data, name, stores, wip, fg_wh)
    ensure_read_only_user(erp)
    print("\nDone. Run python check_setup.py to test the read-only login.")


if __name__ == "__main__":
    try:
        main()
    except ERPError as error:
        sys.exit(f"\nERPNext refused a step: {error}\nFix the cause (README, Step 2, common errors) and run the script again.")
