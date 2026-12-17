from dataclasses import dataclass, field


@dataclass
class Item:
    code: str
    name: str
    uom: str = ""


@dataclass
class StockLine:
    warehouse: str
    on_hand: float
    reserved: float = 0
    on_order: float = 0


@dataclass
class OrderLine:
    item_code: str
    qty: float
    rate: float | None = None
    received_qty: float = 0


@dataclass
class PurchaseOrder:
    number: str
    supplier: str
    ordered_on: str | None
    due_on: str | None
    status: str
    received_pct: float
    lines: list[OrderLine] = field(default_factory=list)


@dataclass
class MaterialNeed:
    item_code: str
    required: float
    available: float


@dataclass
class WorkOrder:
    number: str
    item_code: str
    qty: float
    start_on: str | None
    status: str
    materials: list[MaterialNeed] = field(default_factory=list)


@dataclass
class BomLine:
    item_code: str
    qty: float
    amount: float | None = None


@dataclass
class Bom:
    number: str
    item_code: str
    lines: list[BomLine] = field(default_factory=list)
    material_cost: float | None = None


@dataclass
class Price:
    price_list: str
    amount: float
    currency: str = "MYR"
    supplier: str | None = None


@dataclass
class SalesOrder:
    number: str
    customer: str
    deliver_by: str | None
    status: str
    lines: list[OrderLine] = field(default_factory=list)

