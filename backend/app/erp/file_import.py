"""File import adapter: for an ERP without a usable API (or a stop-gap for one).

The ERP exports CSV files on a schedule (for example every hour) into the import folder on the PartsDesk
server: ERP_IMPORT_DIR in .env, by default data/erp_import. Excel files are saved as CSV (UTF-8). Each file
is optional except items.csv; a lookup is switched on when its file is there. Column names (first row):

  items.csv            code, name, uom
  stock.csv            item_code, warehouse, on_hand, reserved, on_order
  purchase_orders.csv  number, supplier, ordered_on, due_on, status, item_code, qty, rate, received_qty
  sales_orders.csv     number, customer, deliver_by, status, item_code, qty, rate
  prices.csv           item_code, price_list, amount, currency, supplier
  boms.csv             bom, item_code, component, qty, amount
  work_orders.csv      number, item_code, qty, start_on, status, component, required, available

Every answer says how old the data is ("ERP data as of 2026-12-15 10:00"). Data older than the limit set on
the admin page (24 hours by default) counts as unavailable, so the ticket goes to people. Order and work
order files have one row per line: rows with the same number belong together.
"""

import csv
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import ROOT, get_settings
from app.erp.base import ConnectionTest, ErpAdapter, ERPUnavailable
from app.erp.http import day, num
from app.erp.models import (Bom, BomLine, Item, MaterialNeed, OrderLine, Price, PurchaseOrder, SalesOrder,
                            StockLine, WorkOrder)

FILES = {"items": "items.csv", "stock": "stock.csv", "purchase_orders": "purchase_orders.csv",
         "sales_orders": "sales_orders.csv", "item_prices": "prices.csv", "bom": "boms.csv",
         "work_orders": "work_orders.csv"}
MAX_FILE_BYTES = 50 * 1024 * 1024


def import_dir() -> Path:
    configured = get_settings().erp_import_dir
    return Path(configured) if configured else ROOT / "data" / "erp_import"


class FileImportAdapter(ErpAdapter):
    provider = "file_import"
    label = "File import"

    def __init__(self, folder: Path, max_age_hours: float = 24):
        self.folder = folder
        self.max_age = max_age_hours * 3600
        self._cache: dict[str, tuple[float, list[dict]]] = {}
        present = {k for k, f in FILES.items() if (folder / f).is_file()}
        tools = {k for k in present if k != "items"} if "items" in present else set()
        if "bom" in tools:
            tools.add("part_cost")
        self.capabilities = frozenset(tools)
        stamps = [(folder / FILES[k]).stat().st_mtime for k in present]
        self.oldest = min(stamps) if stamps else None
        tz = ZoneInfo(get_settings().company_timezone)
        self.as_of = datetime.fromtimestamp(self.oldest, tz).strftime("%Y-%m-%d %H:%M") if self.oldest else None

    def _rows(self, kind: str) -> list[dict]:
        if self.oldest is None or time.time() - self.oldest > self.max_age:
            raise ERPUnavailable("the exported ERP files are missing or too old")
        path = self.folder / FILES[kind]
        if not path.is_file():
            return []
        stamp = path.stat().st_mtime
        cached = self._cache.get(kind)
        if cached and cached[0] == stamp:
            return cached[1]
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ERPUnavailable(f"{path.name} is larger than 50 MB")
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]
        self._cache[kind] = (stamp, rows)
        return rows

    def _for(self, kind: str, code: str, column: str = "item_code") -> list[dict]:
        return [r for r in self._rows(kind) if r.get(column, "").upper() == code]

    def item(self, code):
        rows = self._for("items", code, "code")
        return Item(code, rows[0].get("name") or code, rows[0].get("uom", "")) if rows else None

    def stock(self, code):
        return [StockLine(r.get("warehouse") or "Main", num(r.get("on_hand")), num(r.get("reserved")),
                          num(r.get("on_order"))) for r in self._for("stock", code)]

    @staticmethod
    def _group(rows: list[dict]) -> dict[str, list[dict]]:
        groups: dict[str, list[dict]] = {}
        for r in rows:
            groups.setdefault(r.get("number", ""), []).append(r)
        return groups

    def _po(self, number: str, rows: list[dict]) -> PurchaseOrder:
        ordered = sum(num(r.get("qty")) for r in rows)
        received = sum(num(r.get("received_qty")) for r in rows)
        first = rows[0]
        return PurchaseOrder(number=number, supplier=first.get("supplier", ""), ordered_on=day(first.get("ordered_on")),
                             due_on=day(first.get("due_on")), status=first.get("status") or "open",
                             received_pct=100 * received / ordered if ordered else 0,
                             lines=[OrderLine(r.get("item_code", "").upper(), num(r.get("qty")),
                                              num(r.get("rate")) if r.get("rate") else None, num(r.get("received_qty")))
                                    for r in rows])

    def purchase_orders_for_item(self, code):
        numbers = {r.get("number") for r in self._for("purchase_orders", code)}
        groups = self._group(self._rows("purchase_orders"))
        orders = [self._po(n, groups[n]) for n in numbers if n in groups]
        return sorted([po for po in orders if po.received_pct < 100], key=lambda po: po.due_on or "9999")[:5]

    def purchase_order(self, number):
        rows = [r for r in self._rows("purchase_orders") if r.get("number", "").upper() == number]
        return self._po(rows[0]["number"], rows) if rows else None

    def work_orders(self, code):
        groups = self._group(self._for("work_orders", code))
        return [WorkOrder(number=n, item_code=code, qty=num(rows[0].get("qty")), start_on=day(rows[0].get("start_on")),
                          status=rows[0].get("status") or "open",
                          materials=[MaterialNeed(r.get("component", "").upper(), num(r.get("required")),
                                                  num(r.get("available"))) for r in rows if r.get("component")])
                for n, rows in groups.items()][:5]

    def bom(self, code):
        rows = self._for("bom", code)
        if not rows:
            return None
        lines = [BomLine(r.get("component", "").upper(), num(r.get("qty")),
                         num(r.get("amount")) if r.get("amount") else None) for r in rows]
        costs = [ln.amount for ln in lines if ln.amount is not None]
        return Bom(number=rows[0].get("bom") or f"BOM {code}", item_code=code, lines=lines,
                   material_cost=round(sum(costs), 4) if costs else None)

    def item_prices(self, code):
        return [Price(r.get("price_list") or "Price", num(r.get("amount")), r.get("currency") or "MYR",
                      r.get("supplier") or None) for r in self._for("item_prices", code)]

    def sales_orders(self, code):
        numbers = {r.get("number") for r in self._for("sales_orders", code)}
        groups = self._group(self._rows("sales_orders"))
        return [SalesOrder(number=n, customer=groups[n][0].get("customer", ""), deliver_by=day(groups[n][0].get("deliver_by")),
                           status=groups[n][0].get("status") or "open",
                           lines=[OrderLine(r.get("item_code", "").upper(), num(r.get("qty")),
                                            num(r.get("rate")) if r.get("rate") else None) for r in groups[n]])
                for n in sorted(numbers) if n in groups][:5]

    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        if not result.add("Import folder", self.folder.is_dir(), str(self.folder) if self.folder.is_dir()
                          else f"{self.folder} does not exist (ERP_IMPORT_DIR in .env)"):
            return result
        if not result.add("items.csv", (self.folder / "items.csv").is_file(), "found" if (self.folder / "items.csv").is_file()
                          else "missing: it is required"):
            return result
        try:
            count = len(self._rows("items"))
            result.add("Read files", True, f"{count} items; files found for: "
                       + ", ".join(sorted(t.replace("_", " ") for t in self.capabilities)))
        except ERPUnavailable as error:
            result.add("Freshness", False, f"{error} (as of {self.as_of})")
            return result
        except (csv.Error, UnicodeDecodeError) as error:
            result.add("Read files", False, f"a file could not be read as UTF-8 CSV ({type(error).__name__})")
            return result
        result.add("Freshness", True, f"data as of {self.as_of}")
        return result


def from_settings(values: dict, secrets: dict) -> FileImportAdapter:
    return FileImportAdapter(import_dir(), float(values.get("max_age_hours") or 24))
