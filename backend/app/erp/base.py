import re
from dataclasses import dataclass, field

from app.erp.models import Bom, Item, Price, PurchaseOrder, SalesOrder, StockLine, WorkOrder

ALL_TOOLS = ("stock", "purchase_orders", "work_orders", "bom", "item_prices", "part_cost", "sales_orders")

TOOL_HELP = {
    "stock": "stock level of an item",
    "purchase_orders": "open purchase orders and delivery dates for an item, or one purchase order by number",
    "work_orders": "planned production and missing materials for an item",
    "bom": "the materials that go into a finished part",
    "item_prices": "buying or selling prices of an item",
    "part_cost": "the cost of making a finished part",
    "sales_orders": "customer orders and delivery dates for a finished part",
}

_SAFE_CODE = re.compile(r"^[A-Z0-9][A-Z0-9._/-]{0,39}$")


READ_ONLY_HINT = ("could not be checked automatically: make sure this login has read-only rights in the ERP")


def clean_code(value: str | None) -> str | None:
    value = (value or "").strip().upper()
    return value if _SAFE_CODE.match(value) else None


class ERPUnavailable(Exception):
    pass


class NotSupported(Exception):
    pass


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    warn: bool = False


@dataclass
class ConnectionTest:
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)

    def add(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append(Check(name, ok, detail))
        return ok

    def warn(self, name: str, detail: str) -> None:
        self.checks.append(Check(name, True, detail, warn=True))


class ErpAdapter:
    provider = "base"
    label = "ERP"
    capabilities: frozenset[str] = frozenset()
    as_of: str | None = None

    def item(self, code: str) -> Item | None: raise NotImplementedError
    def stock(self, code: str) -> list[StockLine]: raise NotImplementedError
    def purchase_orders_for_item(self, code: str) -> list[PurchaseOrder]: raise NotImplementedError
    def purchase_order(self, number: str) -> PurchaseOrder | None: raise NotImplementedError
    def work_orders(self, code: str) -> list[WorkOrder]: raise NotImplementedError
    def bom(self, code: str) -> Bom | None: raise NotImplementedError
    def item_prices(self, code: str) -> list[Price]: raise NotImplementedError
    def sales_orders(self, code: str) -> list[SalesOrder]: raise NotImplementedError

    def test_connection(self) -> ConnectionTest:
        raise NotImplementedError


class NoErp(ErpAdapter):
    provider = "none"
    label = "No ERP"

    def test_connection(self) -> ConnectionTest:
        result = ConnectionTest()
        result.add("No ERP", True, "PartsDesk answers from documents only")
        return result

