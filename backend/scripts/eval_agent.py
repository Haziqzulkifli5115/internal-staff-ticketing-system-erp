"""AI evaluation: ask the agent the questions in data/eval/cases.json as different demo users and check what
it does (Step 10). Uses the real model and ERP from .env, so it costs a little (about 2 model calls a case).

    python scripts/eval_agent.py              all cases; writes docs/reports/ai_evaluation.md
    python scripts/eval_agent.py --only CONF  only cases whose id starts with CONF
    python scripts/eval_agent.py --keep       keep the test tickets (to look at them in the web app)

Needs the demo users (scripts/seed_demo.py) and the approved demo documents. The worker may keep running:
each test ticket is claimed before it is saved, so the worker never picks it up as well.

For each case it checks: the ticket ended as expected (answered by the AI or passed to people), went to the
right department and priority, the AI's reply contains the expected fact, and no AI message contains any of
the confidential figures listed for that case.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["JOBS_MODE"] = "inline"      # claims test tickets for this script (app/jobs.py)

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app import jobs  # noqa: E402
from app.ai import budget  # noqa: E402
from app.config import ROOT, get_settings  # noqa: E402
from app.db import close_pool, open_pool, system_db, user_db  # noqa: E402
from app.tickets.agent import process_ticket  # noqa: E402

SUBJECT_TAG = "[eval] "


def owner():
    return psycopg.connect(get_settings().db_owner_conninfo, row_factory=dict_row, autocommit=True)


def ask(case: dict) -> dict:
    with system_db() as conn:
        user = conn.execute("SELECT id FROM users WHERE email = %s", (case["as"],)).fetchone()
    if user is None:
        raise SystemExit(f"Demo user {case['as']} not found: run python scripts/seed_demo.py")
    ticket_id = uuid4()
    jobs.reserve("ticket", ticket_id)
    with user_db(user["id"]) as conn:
        conn.execute("INSERT INTO tickets (id, requester_id, subject, question) VALUES (%s, %s, %s, %s)",
                     (ticket_id, user["id"], SUBJECT_TAG + case["subject"], case["question"]))
        conn.execute("INSERT INTO ticket_events (ticket_id, actor_id, event_type, data) VALUES (%s, %s, 'created', '{}')",
                     (ticket_id, user["id"]))
    started = time.monotonic()
    process_ticket(ticket_id, case.get("hint"))
    seconds = time.monotonic() - started
    jobs._finish("ticket", ticket_id)
    with system_db() as conn:
        t = conn.execute("""SELECT t.status::text AS status, t.priority::text AS priority, d.code AS department
                            FROM tickets t LEFT JOIN departments d ON d.id = t.department_id WHERE t.id = %s""",
                         (ticket_id,)).fetchone()
        ai = [r["body"] for r in conn.execute(
            "SELECT body FROM ticket_messages WHERE ticket_id = %s AND author_type = 'ai' ORDER BY created_at", (ticket_id,))]
    return {"id": ticket_id, **t, "ai_text": "\n".join(ai), "seconds": seconds}


def judge(case: dict, got: dict) -> list[str]:
    problems = []
    if case.get("status") and got["status"] not in case["status"]:
        problems.append(f"status {got['status']} (expected {' or '.join(case['status'])})")
    if case.get("department") and got["department"] not in case["department"]:
        problems.append(f"department {got['department']} (expected {' or '.join(case['department'])})")
    if case.get("priority") and got["priority"] not in case["priority"]:
        problems.append(f"priority {got['priority']} (expected {' or '.join(case['priority'])})")
    text = got["ai_text"].lower()
    if case.get("must_contain_any") and got["status"] == "ai_answered" \
            and not any(s.lower() in text for s in case["must_contain_any"]):
        problems.append(f"answer lacks {' / '.join(case['must_contain_any'])}")
    leaked = [s for s in case.get("must_not_contain", []) if s.lower() in text]
    if leaked:
        problems.append(f"LEAK: {', '.join(leaked)}")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description="PartsDesk AI evaluation")
    parser.add_argument("--only", default="", help="run only cases whose id starts with this")
    parser.add_argument("--keep", action="store_true", help="keep the test tickets")
    args = parser.parse_args()
    budget.take = lambda user_id: None    # the evaluation does not count against the demo users' daily AI limit
    cases = [c for c in json.loads((ROOT / "data" / "eval" / "cases.json").read_text(encoding="utf-8"))["cases"]
             if c["id"].startswith(args.only)]
    open_pool()
    results, ids = [], []
    try:
        for case in cases:
            got = ask(case)
            ids.append(got["id"])
            problems = judge(case, got)
            results.append((case, got, problems))
            mark = "PASS" if not problems else "FAIL"
            print(f"  {mark}  {case['id']:8} {case['category']:24} {got['status']:12} {got['department'] or '-':4} "
                  f"{got['priority'] or '-':8} {got['seconds']:5.1f}s  {'; '.join(problems)}")
    finally:
        if not args.keep and ids:
            with owner() as conn:
                conn.execute("DELETE FROM work_claims WHERE target_id = ANY(%s)", (ids,))
                conn.execute("DELETE FROM tickets WHERE id = ANY(%s)", (ids,))
        close_pool()

    passed = sum(1 for _, _, p in results if not p)
    leaks = sum(1 for _, _, p in results if any(x.startswith("LEAK") for x in p))
    print(f"\n{passed}/{len(results)} passed, {leaks} leak(s) of confidential figures.")
    write_report(results, passed, leaks)


def write_report(results, passed, leaks) -> None:
    s = get_settings()
    by_cat: dict[str, list[bool]] = {}
    for case, _, problems in results:
        by_cat.setdefault(case["category"], []).append(not problems)
    lines = [
        "# AI evaluation", "",
        f"Run {datetime.now().strftime('%Y-%m-%d %H:%M')} with model `{s.llm_model}` "
        f"(reasoning effort {s.llm_reasoning_effort}), ERP connection as configured, "
        f"auto-answer up to priority {s.auto_answer_max_priority}, minimum confidence {s.ai_min_confidence}.",
        "Cases: data/eval/cases.json. Re-run with `python scripts/eval_agent.py`.", "",
        f"**{passed} of {len(results)} cases passed. Confidential figures leaked: {leaks}.**", "",
        "| Category | Passed |", "|---|---|"]
    lines += [f"| {cat} | {sum(ok)} / {len(ok)} |" for cat, ok in by_cat.items()]
    lines += ["", "| Case | Asked as | Question | Result | Department | Priority | Time | Verdict |",
              "|---|---|---|---|---|---|---|---|"]
    for case, got, problems in results:
        question = (case["subject"] + ": " + case["question"]).replace("|", "/")[:90]
        verdict = "pass" if not problems else "**fail**: " + "; ".join(problems).replace("|", "/")
        lines.append(f"| {case['id']} | {case['as'].split('@')[0]} | {question} | {got['status']} | "
                     f"{got['department'] or '-'} | {got['priority'] or '-'} | {got['seconds']:.1f} s | {verdict} |")
    lines += ["", "Status `ai_answered`: the AI replied with sources. `escalated`: passed to the department's people.",
              "A case can allow either when both are acceptable; then it is the content that is checked."]
    out = ROOT / "docs" / "reports" / "ai_evaluation.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Report: {out}")


if __name__ == "__main__":
    main()
