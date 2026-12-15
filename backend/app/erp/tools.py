"""ERP lookups for the agent, with the access rules from the proposal applied to live data.

Works the same with any ERP: the adapter (app/erp/registry.py) answers in the common format
(app/erp/models.py), and only lookups the connected ERP supports are run. With "No ERP", nothing is looked
up and a question that needed live data goes to people.

Everyone may see stock, order dates and production plans. Prices are confidential: Procurement and Finance
reps and heads, and management. Part costs: Finance reps and heads, and management. A lookup someone may not
see is not run at all; the agent records it as "needs confidential information" and hands the ticket to people.
"""

from dataclasses import dataclass, field
from datetime import date

from app.ai.llm import ErpLookup
from app.erp.base import ERPUnavailable, NotSupported, clean_code
from app.erp.models import PurchaseOrder
from app.erp.registry import get_erp

MAX_LOOKUPS = 6


@dataclass
class Fact:
    text: str
    doctype: str      # the kind of ERP record, e.g. "Purchase Order" (shown with the source)
    name: str         # its number or item code


@dataclass
class ErpResult:
    facts: list[Fact] = field(default_factory=list)
    denied: list[str] = field(default_factory=list)
    unavailable: bool = False
    not_connected: list[str] = field(default_factory=list)   # lookups this installation's ERP cannot answer


def can_see_prices(role: str, dept: str) -> bool:
    return role == "management" or (role in ("dept_rep", "dept_head") and dept in ("PRC", "FIN"))


def can_see_costs(role: str, dept: str) -> bool:
    return role == "management" or (role in ("dept_rep", "dept_head") and dept == "FIN")


def _num(value) -> str:
    value = float(value or 0)
    return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"


def _po_text(po: PurchaseOrder, prices: bool, only_item: str | None = None) -> str:
    today = date.today().isoformat()
    late = (po.due_on or "9999") < today and po.received_pct < 100
    lines = []
    for line in po.lines:
        if only_item and line.item_code != only_item:
            continue
        part = f"{_num(line.qty)} x {line.item_code}"
        if prices and line.rate is not None:
            part += f" at MYR {line.rate}"
        lines.append(part)
    return (f"{po.number} from {po.supplier}: {', '.join(lines)}; due {po.due_on}"
            f"{' (OVERDUE)' if late else ''}; {po.received_pct:.0f}% received; status {po.status}.")


def run_lookups(lookups: list[ErpLookup], role: str, dept: str, handling_dept: str | None = None) -> ErpResult:
    """handling_dept: the department the ticket goes to. Its reps will read the ticket, so confidential
    figures are only used when BOTH the requester and that department may see them."""
    result = ErpResult()
    if not lookups:
        return result
    prices = can_see_prices(role, dept) and (handling_dept is None or can_see_prices("dept_rep", handling_dept))
    costs = can_see_costs(role, dept) and (handling_dept is None or can_see_costs("dept_rep", handling_dept))
    try:
        erp = get_erp()
    except ERPUnavailable:
        result.unavailable = True
        return result
    seen = set()
    for lookup in lookups[:MAX_LOOKUPS]:
        code = clean_code(lookup.item_code)            # never pass odd text to the ERP
        number = clean_code(lookup.document_no)
        key = (lookup.tool, code, number)
        if key in seen or not (code or number):
            continue
        seen.add(key)
        if lookup.tool not in erp.capabilities:
            result.not_connected.append(f"{lookup.tool.replace('_', ' ')} of {code or number}")
            continue
        try:
            if lookup.tool == "item_prices" and not prices:
                result.denied.append(f"prices of {code}")
                continue
            if lookup.tool == "part_cost" and not costs:
                result.denied.append(f"cost of making {code}")
                continue

            if number:
                po = erp.purchase_order(number)
                result.facts.append(Fact(_po_text(po, prices) if po else f"Purchase order {number} was not found.",
                                         "Purchase Order", number))
                continue
            item = erp.item(code)
            if item is None:
                result.facts.append(Fact(f"Item {code} does not exist in the ERP.", "Item", code))
                continue
            name, uom = item.name, item.uom

            if lookup.tool == "stock":
                lines = erp.stock(code)
                if not lines:
                    result.facts.append(Fact(f"No stock of {code} ({name}).", "Stock", code))
                for b in lines:
                    result.facts.append(Fact(
                        f"Stock of {code} ({name}) in {b.warehouse}: {_num(b.on_hand)} {uom} "
                        f"(reserved {_num(b.reserved)}, on order {_num(b.on_order)}).", "Stock", code))
            elif lookup.tool == "purchase_orders":
                orders = erp.purchase_orders_for_item(code)
                if not orders:
                    result.facts.append(Fact(f"No open purchase orders for {code} ({name}).", "Purchase Order", code))
                for po in orders:
                    result.facts.append(Fact(_po_text(po, prices, code), "Purchase Order", po.number))
            elif lookup.tool == "work_orders":
                orders = erp.work_orders(code)
                if not orders:
                    result.facts.append(Fact(f"No open work orders for {code} ({name}).", "Work Order", code))
                for wo in orders:
                    needs = []
                    for m in wo.materials:
                        short = f" SHORT by {_num(m.required - m.available)}" if m.available < m.required else ""
                        needs.append(f"{m.item_code} needs {_num(m.required)}, {_num(m.available)} in store{short}")
                    result.facts.append(Fact(
                        f"{wo.number}: make {_num(wo.qty)} x {code} ({name}) from {wo.start_on}, "
                        f"status {wo.status}. Materials: {'; '.join(needs)}.", "Work Order", wo.number))
            elif lookup.tool in ("bom", "part_cost"):
                bom = erp.bom(code)
                if bom is None:
                    result.facts.append(Fact(f"{code} has no bill of materials.", "BOM", code))
                    continue
                show_cost = lookup.tool == "part_cost"
                parts = [f"{_num(line.qty)} x {line.item_code}"
                         + (f" (MYR {line.amount})" if show_cost and line.amount is not None else "")
                         for line in bom.lines]
                text = f"Bill of materials {bom.number} for {code} ({name}): {', '.join(parts)}."
                if show_cost and bom.material_cost is not None:
                    text += f" Material cost MYR {bom.material_cost} per piece (excludes labour and overhead)."
                result.facts.append(Fact(text, "BOM", bom.number))
            elif lookup.tool == "item_prices":
                for p in erp.item_prices(code):
                    who = f" from {p.supplier}" if p.supplier else ""
                    result.facts.append(Fact(f"{p.price_list} price of {code}{who}: {p.currency} {p.amount:g}.",
                                             "Item Price", code))
            elif lookup.tool == "sales_orders":
                orders = erp.sales_orders(code)
                if not orders:
                    result.facts.append(Fact(f"No open customer orders for {code}.", "Sales Order", code))
                for so in orders:
                    qty = sum(line.qty for line in so.lines if line.item_code == code)
                    result.facts.append(Fact(f"{so.number} for {so.customer}: {_num(qty)} x {code} to deliver by "
                                             f"{so.deliver_by}; status {so.status}.", "Sales Order", so.number))
        except NotSupported:
            result.not_connected.append(f"{lookup.tool.replace('_', ' ')} of {code or number}")
        except ERPUnavailable:
            result.unavailable = True
            break
    if erp.as_of:   # a copy of the ERP's data (file import): say how old it is
        for fact in result.facts:
            fact.text += f" (ERP data as of {erp.as_of})"
    return result
