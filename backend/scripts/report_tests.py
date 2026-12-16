"""Run the whole test suite and write the results as a report (Step 10).

    python scripts/report_tests.py      writes docs/reports/test_results.md

Same tests as `pytest`; this only adds a readable summary per test file for the capstone report.
"""

import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WHAT = {
    "test_access_rules.py": "Row-level security: who can see and change which tickets and documents",
    "test_accounts.py": "Sign-up, e-mail rules, passwords, login, lockout, tokens, refresh and theft detection",
    "test_documents.py": "Uploads, file checks, text extraction, chunking, hidden-instruction detection, search",
    "test_agent.py": "The AI agent: answers, escalation, confidential figures, routing, deadlines",
    "test_worker.py": "Background worker, claims and retries, daily AI limits, production settings check",
    "test_hardening.py": "Request size limits and security headers",
    "test_erp.py": "Common ERP format, No ERP mode, admin ERP connection page, encrypted secrets",
    "test_erp_adapters.py": "Each ERP adapter with recorded replies (ERPNext, Odoo, SAP, Dynamics, AutoCount, SQL Account, generic, file import)",
}


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        xml_path = Path(tmp) / "results.xml"
        code = subprocess.call([sys.executable, "-m", "pytest", "-q", f"--junitxml={xml_path}"],
                               cwd=ROOT / "backend")
        tree = ET.parse(xml_path)
    files: dict[str, dict] = {}
    failures = []
    for case in tree.iter("testcase"):
        name = (case.get("classname") or "").split(".")[-1] + ".py"
        row = files.setdefault(name, {"passed": 0, "failed": 0, "skipped": 0, "seconds": 0.0})
        row["seconds"] += float(case.get("time") or 0)
        if case.find("failure") is not None or case.find("error") is not None:
            row["failed"] += 1
            failures.append(f"{name}::{case.get('name')}")
        elif case.find("skipped") is not None:
            row["skipped"] += 1
        else:
            row["passed"] += 1
    total = {k: sum(r[k] for r in files.values()) for k in ("passed", "failed", "skipped", "seconds")}
    lines = ["# Automated test results", "",
             f"Run {datetime.now().strftime('%Y-%m-%d %H:%M')} with `python scripts/report_tests.py` "
             f"(Python {sys.version.split()[0]}). The tests use the real PostgreSQL database with row-level security, "
             "Redis, and stand-ins for the AI model, the embeddings and the ERP, so they are free and repeatable.", "",
             f"**{total['passed']} passed, {total['failed']} failed, {total['skipped']} skipped "
             f"in {total['seconds']:.0f} s.**", "",
             "| Test file | What it checks | Passed | Failed | Time |", "|---|---|---|---|---|"]
    for name, r in sorted(files.items()):
        lines.append(f"| {name} | {WHAT.get(name, '')} | {r['passed']} | {r['failed']} | {r['seconds']:.1f} s |")
    if failures:
        lines += ["", "Failed:", ""] + [f"- {f}" for f in failures]
    out = ROOT / "docs" / "reports" / "test_results.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport: {out}")
    sys.exit(code)


if __name__ == "__main__":
    main()
