"""The common format: what PartsDesk understands about ERP data, whatever ERP it came from.

Every adapter (app/erp/erpnext.py today; SAP, Odoo and others as designed in docs/ERP_INTEGRATION.md)
translates its ERP's records into these, so the agent, the access rules and the tests never depend on how
one particular ERP names its fields. Dates are ISO strings (YYYY-MM-DD); amounts are in `currency`.
"""

from dataclasses import dataclass, field


@dataclass
class Item:
    code: str
    name: str
    uom: str = ""                     # unit of measure, e.g. Kg, Nos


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
    rate: float | None = None         # unit price: confidential, shown only to those allowed
    received_qty: float = 0


@dataclass
class PurchaseOrder:
    number: str
    supplier: str
    ordered_on: str | None
    due_on: str | None
    status: str                       # in words, e.g. "to receive", "submitted (open)"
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
    amount: float | None = None       # material cost of this line: confidential


@dataclass
class Bom:
    number: str
    item_code: str
    lines: list[BomLine] = field(default_factory=list)
    material_cost: float | None = None


@dataclass
class Price:
    price_list: str                   # e.g. "Standard Buying", "Standard Selling"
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
