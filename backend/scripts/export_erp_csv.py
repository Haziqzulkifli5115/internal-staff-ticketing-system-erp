"""Write the mock ERP data as the CSV files the "file import" connection reads (README Step 9).

    python scripts/export_erp_csv.py            into ERP_IMPORT_DIR (default data/erp_import)
    python scripts/export_erp_csv.py --out DIR  somewhere else

In real life the customer's ERP exports these files on a schedule. Here the mock data stands in, so the file
import can be shown end to end: run this, choose "ERP without an API (file import)" on the ERP connection page,
press Test connection, then ask a stock question.
"""

import argparse
import csv
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ERP_PROVIDER", "fake")

from app.erp.erpnext import ERPNextAdapter, FakeERPNextAPI  # noqa: E402
from app.erp.file_import import FILES, import_dir  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    folder = parser.parse_args().out or import_dir()
    folder.mkdir(parents=True, exist_ok=True)
    api = FakeERPNextAPI()
    erp = ERPNextAdapter(api)
    rows: dict[str, list[list]] = {k: [] for k in FILES}
    seen_po, seen_so = set(), set()
    for code in api.items:
        item = erp.item(code)
        rows["items"].append([item.code, item.name, item.uom])
        for s in erp.stock(code):
            rows["stock"].append([code, s.warehouse, s.on_hand, s.reserved, s.on_order])
        for po in erp.purchase_orders_for_item(code):
            if po.number not in seen_po:
                seen_po.add(po.number)
                for ln in po.lines:
                    rows["purchase_orders"].append([po.number, po.supplier, po.ordered_on, po.due_on, po.status,
                                                    ln.item_code, ln.qty, ln.rate, ln.received_qty])
        for so in erp.sales_orders(code):
            if so.number not in seen_so:
                seen_so.add(so.number)
                for ln in so.lines:
                    rows["sales_orders"].append([so.number, so.customer, so.deliver_by, so.status, ln.item_code,
                                                 ln.qty, ln.rate])
        for p in erp.item_prices(code):
            rows["item_prices"].append([code, p.price_list, p.amount, p.currency, p.supplier or ""])
        bom = erp.bom(code)
        for ln in (bom.lines if bom else []):
            rows["bom"].append([bom.number, code, ln.item_code, ln.qty, ln.amount if ln.amount is not None else ""])
        for wo in erp.work_orders(code):
            for m in wo.materials:
                rows["work_orders"].append([wo.number, code, wo.qty, wo.start_on, wo.status, m.item_code,
                                            m.required, m.available])
    headers = {
        "items": "code,name,uom", "stock": "item_code,warehouse,on_hand,reserved,on_order",
        "purchase_orders": "number,supplier,ordered_on,due_on,status,item_code,qty,rate,received_qty",
        "sales_orders": "number,customer,deliver_by,status,item_code,qty,rate",
        "item_prices": "item_code,price_list,amount,currency,supplier", "bom": "bom,item_code,component,qty,amount",
        "work_orders": "number,item_code,qty,start_on,status,component,required,available"}
    for kind, name in FILES.items():
        with (folder / name).open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(headers[kind].split(","))
            writer.writerows(rows[kind])
        print(f"  {name:22} {len(rows[kind])} rows")
    print(f"Written to {folder}")


if __name__ == "__main__":
    main()
