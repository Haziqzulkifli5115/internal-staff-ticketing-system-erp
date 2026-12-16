"""The PartsDesk agent: a LangGraph state graph that handles one new ticket.

    guard -> triage -> gather -> draft -> decide -> answer
                          \\_______________/      \\-> escalate

guard    check the question for attempts to instruct the AI (no model involved)
triage   model: department, priority, category, which ERP lookups would help
gather   search the documents the REQUESTER may read; run the ERP lookups the requester's role allows
draft    model: answer only from those sources, with citations, or say what is missing
decide   plain code, not the model: answer only if every rule passes, otherwise escalate
answer   save the answer with its sources
escalate route to the department, set the response deadline, e-mail the reps with the facts found

The model never decides on its own what data to fetch or who may see it; the code does.
"""

import html
import logging
from typing import TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from psycopg.types.json import Jsonb

from app.ai import budget
from app.ai.llm import Draft, Triage, get_llm
from app.audit import audit
from app.config import get_settings
from app.db import system_db
from app.documents.extract import _INJECTION
from app.documents.service import Hit, search
from app.erp.base import ALL_TOOLS, TOOL_HELP, ERPUnavailable
from app.tickets.routing import guess_department, guess_priority
from app.erp.registry import get_erp
from app.erp.tools import ErpResult, run_lookups
from app.mailer import queue_email
from app.tickets.service import department_people

log = logging.getLogger(__name__)

PRIORITY_ORDER = ["low", "medium", "high", "critical"]
DEPARTMENT_SCOPE = {
    "ENG": "drawings, specifications, tolerances, design changes, material selection",
    "PRD": "production schedule, work orders, shifts, downtime, machines",
    "QUA": "inspection, PPAP, IATF 16949, defects, customer complaints",
    "PRC": "suppliers, purchase orders, deliveries, lead times, buying prices and contracts",
    "FIN": "part costs, margins, selling prices, budgets, expense claims, invoices",
    "HR": "leave, salary, benefits, hiring, staff policies",
    "IT": "accounts, passwords, laptops, network, the PartsDesk system itself",
}


class TicketState(TypedDict, total=False):
    ticket_id: UUID
    requester_id: UUID
    requester_name: str
    role: str
    dept_code: str
    subject: str
    question: str
    department_hint: str | None
    suspicious: bool
    triage: Triage | None
    triage_error: str | None
    hits: list[Hit]
    erp: ErpResult
    draft: Draft | None
    sources: list[dict]
    decision: str
    reasons: list[str]


# ---------------------------------------------------------------- nodes

def guard(state: TicketState) -> dict:
    text = f"{state['subject']}\n{state['question']}"
    return {"suspicious": bool(_INJECTION.search(text))}


def _erp_tools_text() -> str:
    """Only offer the AI the lookups this installation's ERP can answer."""
    try:
        tools = [t for t in ALL_TOOLS if t in get_erp().capabilities]
    except ERPUnavailable:
        tools = list(ALL_TOOLS)          # the lookup itself will report the ERP as unavailable
    if not tools:
        return "- none: no ERP is connected, so always return an empty list of ERP lookups"
    return "\n".join(f"- {t}: {TOOL_HELP[t]}" for t in tools)


def triage(state: TicketState) -> dict:
    departments = "\n".join(f"- {code}: {scope}" for code, scope in DEPARTMENT_SCOPE.items())
    try:
        result = get_llm().triage(state["subject"], state["question"], departments, _erp_tools_text())
    except Exception as error:
        log.warning("Triage failed for ticket %s: %s", state["ticket_id"], error)
        return {"triage": None, "triage_error": type(error).__name__}
    if result.department_code not in DEPARTMENT_SCOPE:   # the model must pick from the list
        result.department_code = state.get("department_hint") or "IT"
    return {"triage": result, "triage_error": None}


def gather(state: TicketState) -> dict:
    if state.get("suspicious") or state.get("triage") is None:
        return {"hits": [], "erp": ErpResult(), "sources": []}
    query = f"{state['subject']} {state['question']}"
    handling = state["triage"].department_code
    try:
        hits = search(state["requester_id"], query, limit=8)   # as the requester: access rules apply
    except Exception as error:
        log.warning("Search failed for ticket %s: %s", state["ticket_id"], error)
        hits = []
    # The handling department's staff will read this ticket too, so only use what they may also see:
    # general documents, or documents of that department. Restricted documents are never given to the AI.
    hits = [h for h in hits if h.sensitivity == "general"
            or (h.department_code == handling and h.sensitivity in ("department", "confidential"))][:6]
    erp = run_lookups(state["triage"].erp_lookups, state["role"], state["dept_code"], handling)
    sources = [{"id": f"D{i}", "kind": "document", "hit": h} for i, h in enumerate(hits, 1)]
    sources += [{"id": f"E{i}", "kind": "erp", "fact": f} for i, f in enumerate(erp.facts, 1)]
    return {"hits": hits, "erp": erp, "sources": sources}


def _sources_block(sources: list[dict]) -> str:
    blocks = []
    for s in sources:
        if s["kind"] == "document":
            h = s["hit"]
            body = h.content.replace("</source>", "")
            blocks.append(f'<source id="{s["id"]}" title="{html.escape(h.title)}" department="{h.department_code}">'
                          f"\n{body}\n</source>")
        else:
            f = s["fact"]
            blocks.append(f'<source id="{s["id"]}" type="ERP {f.doctype}" ref="{html.escape(f.name)}">\n{f.text}\n</source>')
    return "\n".join(blocks) or "(no sources found)"


def draft(state: TicketState) -> dict:
    denied = state["erp"].denied
    note = ("Some information asked about is confidential for this employee and was NOT given to you: "
            f"{', '.join(denied)}. Do not guess it." if denied else "Answer only what the sources support.")
    try:
        result = get_llm().draft(state["subject"], state["question"], _sources_block(state["sources"]), note)
    except Exception as error:
        log.warning("Drafting failed for ticket %s: %s", state["ticket_id"], error)
        result = None
    return {"draft": result}


def decide(state: TicketState) -> dict:
    """Plain rules. Every one must pass for the AI to answer by itself."""
    s = get_settings()
    reasons = []
    t, d = state.get("triage"), state.get("draft")
    if state.get("suspicious"):
        reasons.append("the question contains text that tries to instruct the AI")
    if t is None:
        reasons.append("the AI could not classify the question")
    else:
        if PRIORITY_ORDER.index(t.priority) > PRIORITY_ORDER.index(s.auto_answer_max_priority):
            reasons.append(f"it is {t.priority} priority")
        if state["erp"].denied:
            reasons.append(f"it needs confidential information ({', '.join(state['erp'].denied)})")
        if state["erp"].unavailable:
            reasons.append("the ERP could not be reached for live data")
        if state["erp"].not_connected:
            reasons.append("it needs live ERP data that is not connected to PartsDesk "
                           f"({', '.join(state['erp'].not_connected)})")
    if not reasons:
        known = {src["id"] for src in state.get("sources", [])}
        if d is None:
            reasons.append("the AI could not write an answer")
        elif not d.can_answer:
            reasons.append("the documents and ERP data do not answer it" + (f" ({d.missing})" if d.missing else ""))
        elif d.confidence < s.ai_min_confidence:
            reasons.append("the AI is not confident enough")
        elif not set(d.source_ids) & known:
            reasons.append("the answer was not backed by a source")
        elif _INJECTION.search(d.answer) or "system prompt" in d.answer.lower():
            reasons.append("the answer failed the safety check")
    return {"decision": "escalate" if reasons else "answer", "reasons": reasons}


def _classification(conn, state: TicketState) -> str:
    t = state.get("triage")
    if t:
        dept_code, priority = t.department_code, t.priority
    else:   # no AI: sort by keywords (app/tickets/routing.py), then the requester's suggestion, then IT
        dept_code = (guess_department(state.get("subject", ""), state.get("question", ""))
                     or state.get("department_hint") or "IT")
        priority = guess_priority(state.get("subject", ""), state.get("question", ""))
    conn.execute(
        """UPDATE tickets SET department_id = (SELECT id FROM departments WHERE code = %s), priority = %s,
                              category = %s, ai_reasoning = %s, ai_confidence = %s
           WHERE id = %s""",
        (dept_code, priority, (t.category[:60] if t else "unclassified"),
         (t.reasoning[:4000] if t else f"Not classified: {state.get('triage_error')}"),
         (state["draft"].confidence if state.get("draft") else None), state["ticket_id"]))
    conn.execute("INSERT INTO ticket_events (ticket_id, event_type, data) VALUES (%s, 'classified', %s)",
                 (state["ticket_id"], Jsonb({"department": dept_code, "priority": priority,
                                             "erp_lookups": [lk.model_dump() for lk in t.erp_lookups] if t else []})))
    if state.get("suspicious"):
        audit(conn, "ai.injection_suspected", actor_id=state["requester_id"], target_type="ticket",
              target_id=state["ticket_id"])
    return dept_code


def _save_sources(conn, message_id: UUID, sources: list[dict], used: set[str] | None) -> None:
    for s in sources:
        if used is not None and s["id"] not in used:
            continue
        if s["kind"] == "document":
            h = s["hit"]
            conn.execute("""INSERT INTO ticket_sources (message_id, kind, document_id, chunk_id, document_title,
                                snippet, score) VALUES (%s, 'document', %s, %s, %s, %s, %s)""",
                         (message_id, h.document_id, h.chunk_id, h.title[:200], h.content[:2000], h.score))
        else:
            f = s["fact"]
            conn.execute("""INSERT INTO ticket_sources (message_id, kind, erp_doctype, erp_name, snippet)
                            VALUES (%s, 'erp', %s, %s, %s)""", (message_id, f.doctype, f.name[:140], f.text[:2000]))


def answer(state: TicketState) -> dict:
    with system_db() as conn:
        _classification(conn, state)
        d = state["draft"]
        message_id = conn.execute(
            "INSERT INTO ticket_messages (ticket_id, author_type, body) VALUES (%s, 'ai', %s) RETURNING id",
            (state["ticket_id"], d.answer[:10000])).fetchone()["id"]
        _save_sources(conn, message_id, state["sources"], set(d.source_ids))
        conn.execute("""UPDATE tickets SET status = 'ai_answered', first_response_at = now() WHERE id = %s""",
                     (state["ticket_id"],))
        conn.execute("INSERT INTO ticket_events (ticket_id, event_type, data) VALUES (%s, 'ai_answered', %s)",
                     (state["ticket_id"], Jsonb({"confidence": d.confidence, "sources": d.source_ids})))
    return {}


def escalate(state: TicketState) -> dict:
    settings = get_settings()
    with system_db() as conn:
        dept_code = _classification(conn, state)
        ticket = conn.execute(
            """UPDATE tickets t SET status = 'escalated',
                   sla_due_at = now() + make_interval(hours => (SELECT first_response_hours FROM sla_policies
                                                                WHERE priority = t.priority))
               WHERE id = %s RETURNING ticket_no, priority::text AS priority,
                   to_char(sla_due_at AT TIME ZONE %s, 'DD Mon YYYY, HH24:MI') AS due""",
            (state["ticket_id"], settings.company_timezone)).fetchone()
        dept = conn.execute("SELECT name, email::text AS email FROM departments WHERE code = %s", (dept_code,)).fetchone()
        reasons = "; ".join(state["reasons"])
        body = (f"I have passed your question to {dept['name']}, because {reasons}. "
                f"Someone from {dept['name']} will reply here; the target for a first reply is {ticket['due']}.")
        message_id = conn.execute(
            "INSERT INTO ticket_messages (ticket_id, author_type, body) VALUES (%s, 'ai', %s) RETURNING id",
            (state["ticket_id"], body)).fetchone()["id"]
        # Keep what was found, so the department starts with the facts (the requester may see all of it)
        _save_sources(conn, message_id, state.get("sources", []), None)
        conn.execute("INSERT INTO ticket_events (ticket_id, event_type, data) VALUES (%s, 'escalated', %s)",
                     (state["ticket_id"], Jsonb({"department": dept_code, "reasons": state["reasons"]})))

        recipients = department_people(conn, dept_code)
        if not recipients and dept["email"]:
            recipients = [{"email": dept["email"], "full_name": dept["name"]}]
        facts = "\n".join(f"- {s['fact'].text}" for s in state.get("sources", []) if s["kind"] == "erp")
        docs = "\n".join(f"- {s['hit'].title}" for s in state.get("sources", []) if s["kind"] == "document")
        t = state.get("triage")
        for person in recipients:
            queue_email(conn, "escalation", person["email"],
                        f"[{ticket['priority'].upper()}] {ticket['ticket_no']}: {state['subject'][:150]}",
                        f"Hi {person['full_name']},\n\nA question needs {dept['name']}.\n\n"
                        f"Ticket: {ticket['ticket_no']}  Priority: {ticket['priority']}  Reply by: {ticket['due']}\n"
                        f"From: {state['requester_name']} ({state['dept_code']})\n"
                        f"Why it came to you: {reasons}\n\n"
                        f"Summary: {t.summary if t else state['subject']}\n\nQuestion:\n{state['question']}\n\n"
                        f"Live ERP data found:\n{facts or '- none'}\n\nDocuments found:\n{docs or '- none'}\n\n"
                        f"Open it: {settings.frontend_url}/tickets/{state['ticket_id']}", state["ticket_id"])
    return {}


# ---------------------------------------------------------------- graph

def _after_gather(state: TicketState) -> str:
    return "decide" if state.get("suspicious") or state.get("triage") is None else "draft"


def build_graph():
    g = StateGraph(TicketState)
    for name, fn in [("guard", guard), ("triage", triage), ("gather", gather), ("draft", draft),
                     ("decide", decide), ("answer", answer), ("escalate", escalate)]:
        g.add_node(name, fn)
    g.add_edge(START, "guard")
    g.add_edge("guard", "triage")
    g.add_edge("triage", "gather")
    g.add_conditional_edges("gather", _after_gather, {"draft": "draft", "decide": "decide"})
    g.add_edge("draft", "decide")
    g.add_conditional_edges("decide", lambda s: s["decision"], {"answer": "answer", "escalate": "escalate"})
    g.add_edge("answer", END)
    g.add_edge("escalate", END)
    return g.compile()


_graph = None


def process_ticket(ticket_id: UUID, department_hint: str | None = None) -> str | None:
    """Run the agent on a new ticket. Never raises: if anything breaks, the ticket goes to people."""
    global _graph
    _graph = _graph or build_graph()
    with system_db() as conn:
        row = conn.execute(
            """SELECT t.id, t.subject, t.question, t.status::text AS status, u.id AS requester_id,
                      u.full_name, u.role::text AS role, d.code AS dept_code
               FROM tickets t JOIN users u ON u.id = t.requester_id JOIN departments d ON d.id = u.department_id
               WHERE t.id = %s""", (ticket_id,)).fetchone()
    if row is None or row["status"] != "new":
        return None
    state: TicketState = {"ticket_id": row["id"], "requester_id": row["requester_id"], "requester_name": row["full_name"],
                          "role": row["role"], "dept_code": row["dept_code"], "subject": row["subject"],
                          "question": row["question"], "department_hint": department_hint}
    over_limit = budget.take(row["requester_id"])
    if over_limit:
        return hand_to_people(state, over_limit)
    try:
        final = _graph.invoke(state)
        return final["decision"]
    except Exception:
        log.exception("Agent failed on ticket %s; sending it to people", ticket_id)
        return hand_to_people(state, "the AI assistant had a technical problem")


def hand_to_people(state: TicketState, reason: str) -> str:
    """Send the ticket to a department without the AI (suggested department, or IT)."""
    fallback = {**state, "triage": None, "triage_error": reason, "sources": [], "erp": ErpResult(), "reasons": [reason]}
    try:
        escalate(fallback)
    except Exception:
        log.exception("Even the fallback escalation failed for ticket %s", state["ticket_id"])
        _last_resort(state["ticket_id"], state.get("department_hint"))
    return "escalate"


def _last_resort(ticket_id: UUID, department_hint: str | None) -> None:
    """Simplest possible hand-over, so a ticket can never stay stuck at 'new'."""
    try:
        with system_db() as conn:
            conn.execute(
                """UPDATE tickets SET status = 'escalated', priority = coalesce(priority, 'medium'),
                       department_id = coalesce(department_id, (SELECT id FROM departments WHERE code = %s)),
                       sla_due_at = now() + interval '8 hours'
                   WHERE id = %s AND status = 'new'""", (department_hint or "IT", ticket_id))
            conn.execute("INSERT INTO ticket_events (ticket_id, event_type, data) VALUES (%s, 'escalated', %s)",
                         (ticket_id, Jsonb({"reasons": ["the AI assistant had a technical problem"]})))
    except Exception:
        log.exception("Last-resort hand-over failed for ticket %s", ticket_id)
