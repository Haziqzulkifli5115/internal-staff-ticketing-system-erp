"""ERP lookups for the agent, with the access rules from the proposal applied to live data.

Everyone may see stock, order dates and production plans. Prices are confidential: Procurement and Finance
reps and heads, and management. Part costs: Finance reps and heads, and management. A lookup someone may not
see is not run at all; the agent records it as "needs confidential information" and hands the ticket to people.
"""

import re
from dataclasses import dataclass, field
from datetime import date

from app.ai.llm import ErpLookup
from app.erp.client import ERPUnavailable, get_erp

ITEM_CODE = re.compile(r"^(RM|FG)-[A-Z0-9]{2,6}-[A-Z0-9]{2,6}$")
PO_NUMBER = re.compile(r"^PUR-ORD-\d{4}-\d{5}$")
MAX_LOOKUPS = 6


@dataclass
class Fact:
    text: str
    doctype: str
    name: str


@dataclass
class ErpResult:
    facts: list[Fact] = field(default_factory=list)
    denied: list[str] = field(default_factory=list)
    unavailable: bool = False


def can_see_prices(role: str, dept: str) -> bool:
    return role == "management" or (role in ("dept_rep", "dept_head") and dept in ("PRC", "FIN"))


def can_see_costs(role: str, dept: str) -> bool:
    return role == "management" or (role in ("dept_rep", "dept_head") and dept == "FIN")


def _num(value) -> str:
    return f"{float(value or 0):,.0f}" if float(value or 0) == int(float(value or 0)) else f"{float(value):,.2f}"


def _status(doc: dict) -> str:
    """ERPNext can leave the text status at 'Draft' on a document that was submitted; trust docstatus."""
    status = doc.get("status") or ""
    if doc.get("docstatus") == 1 and status in ("", "Draft"):
        return "submitted (open)"
    if doc.get("docstatus") == 2:
        return "cancelled"
    return status or "unknown"


def _po_text(po: dict, prices: bool, only_item: str | None = None) -> str:
    today = date.today().isoformat()
    received = float(po.get("per_received") or 0)
    late = po.get("schedule_date", "9999") < today and received < 100
    lines = []
    for line in po.get("items", []):
        if only_item and line["item_code"] != only_item:
            continue
        part = f"{_num(line['qty'])} x {line['item_code']}"
        if prices:
            part += f" at MYR {line.get('rate')}"
        lines.append(part)
    return (f"{po['name']} from {po['supplier']}: {', '.join(lines)}; due {po.get('schedule_date')}"
            f"{' (OVERDUE)' if late else ''}; {received:.0f}% received; status {_status(po)}.")


def run_lookups(lookups: list[ErpLookup], role: str, dept: str, handling_dept: str | None = None) -> ErpResult:
    """handling_dept: the department the ticket goes to. Its reps will read the ticket, so confidential
    figures are only used when BOTH the requester and that department may see them."""
    result = ErpResult()
    prices = can_see_prices(role, dept) and (handling_dept is None or can_see_prices("dept_rep", handling_dept))
    costs = can_see_costs(role, dept) and (handling_dept is None or can_see_costs("dept_rep", handling_dept))
    erp = get_erp()
    seen = set()
    for lookup in lookups[:MAX_LOOKUPS]:
        code = (lookup.item_code or "").strip().upper() or None
        number = (lookup.document_no or "").strip().upper() or None
        if code and not ITEM_CODE.match(code):
            continue                      # never pass odd text to the ERP
        if number and not PO_NUMBER.match(number):
            continue
        key = (lookup.tool, code, number)
        if key in seen or not (code or number):
            continue
        seen.add(key)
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
            name, uom = item.get("item_name", code), item.get("stock_uom", "")

            if lookup.tool == "stock":
                bins = erp.stock(code)
                if not bins:
                    result.facts.append(Fact(f"No stock of {code} ({name}).", "Bin", code))
                for b in bins:
                    result.facts.append(Fact(
                        f"Stock of {code} ({name}) in {b['warehouse']}: {_num(b['actual_qty'])} {uom} "
                        f"(reserved {_num(b.get('reserved_qty'))}, on order {_num(b.get('ordered_qty'))}).", "Bin", code))
            elif lookup.tool == "purchase_orders":
                orders = erp.purchase_orders_for_item(code)
                if not orders:
                    result.facts.append(Fact(f"No open purchase orders for {code} ({name}).", "Purchase Order", code))
                for po in orders:
                    result.facts.append(Fact(_po_text(po, prices, code), "Purchase Order", po["name"]))
            elif lookup.tool == "work_orders":
                orders = erp.work_orders(code)
                if not orders:
                    result.facts.append(Fact(f"No open work orders for {code} ({name}).", "Work Order", code))
                for wo in orders:
                    needs = []
                    for line in wo.get("required_items", []):
                        need, have = float(line["required_qty"]), float(line.get("available_qty_at_source_warehouse") or 0)
                        short = f" SHORT by {_num(need - have)}" if have < need else ""
                        needs.append(f"{line['item_code']} needs {_num(need)}, {_num(have)} in store{short}")
                    result.facts.append(Fact(
                        f"{wo['name']}: make {_num(wo['qty'])} x {code} ({name}) from {wo.get('planned_start_date')}, "
                        f"status {_status(wo)}. Materials: {'; '.join(needs)}.", "Work Order", wo["name"]))
            elif lookup.tool in ("bom", "part_cost"):
                bom = erp.bom(code)
                if bom is None:
                    result.facts.append(Fact(f"{code} has no bill of materials.", "BOM", code))
                    continue
                show_cost = lookup.tool == "part_cost"
                parts = [f"{_num(line['qty'])} x {line['item_code']}" + (f" (MYR {line.get('amount')})" if show_cost else "")
                         for line in bom.get("items", [])]
                text = f"Bill of materials {bom['name']} for {code} ({name}): {', '.join(parts)}."
                if show_cost:
                    text += f" Material cost MYR {bom.get('total_cost')} per piece (excludes labour and overhead)."
                result.facts.append(Fact(text, "BOM", bom["name"]))
            elif lookup.tool == "item_prices":
                for p in erp.item_prices(code):
                    who = f" from {p['supplier']}" if p.get("supplier") else ""
                    result.facts.append(Fact(f"{p['price_list']} price of {code}{who}: {p.get('currency', 'MYR')} "
                                             f"{p['price_list_rate']}.", "Item Price", code))
            elif lookup.tool == "sales_orders":
                orders = erp.sales_orders(code)
                if not orders:
                    result.facts.append(Fact(f"No open customer orders for {code}.", "Sales Order", code))
                for so in orders:
                    qty = sum(float(line["qty"]) for line in so.get("items", []) if line["item_code"] == code)
                    result.facts.append(Fact(f"{so['name']} for {so['customer']}: {_num(qty)} x {code} to deliver by "
                                             f"{so.get('delivery_date')}; status {_status(so)}.", "Sales Order", so["name"]))
        except ERPUnavailable:
            result.unavailable = True
            break
    return result
