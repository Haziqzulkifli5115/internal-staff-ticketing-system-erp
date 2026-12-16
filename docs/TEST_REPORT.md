# PartsDesk test report

Four kinds of testing, each repeatable with one command. The numbers live in the generated reports in
docs/reports, so they always match the last run.

| Kind | What it shows | Command (backend folder, venv on) | Result |
|---|---|---|---|
| Automated tests | Every rule works: access, accounts, documents, agent, worker, security, ERPs | `python scripts/report_tests.py` | [reports/test_results.md](reports/test_results.md) |
| AI evaluation | The real model answers what it should and leaks nothing, including against trick prompts | `python scripts/eval_agent.py` | [reports/ai_evaluation.md](reports/ai_evaluation.md) |
| Load test | Response times with many people at once | see *Load test* below | `backend/loadtest/results/*_stats.csv` |
| Live checks | The whole system end to end in the browser | the checklist below | ticked by hand |

## 1. Automated tests (pytest)

They run against the real PostgreSQL database with row-level security switched on, and the real Redis. The
AI model, the embeddings and the ERP are replaced by stand-ins, so the tests are free, fast and give the same
result every time. Each test cleans up after itself.

| File | Covers |
|---|---|
| test_access_rules.py | Row-level security: who can see and change which tickets and documents, per role and department, including attempts to read or change what is not yours |
| test_accounts.py | Sign-up rules (company domain, disposable e-mail, password strength), confirmation, login, lockout, forged and expired tokens, refresh rotation, token theft, two tabs refreshing at once |
| test_documents.py | Upload checks (type from content, size, zip bombs, password-protected PDFs), extraction, chunking, hidden-instruction detection, approval, hybrid search respecting access |
| test_agent.py | The agent: answers with sources, escalates when unsure or urgent, never uses confidential figures for the wrong people, re-routing, deadlines and moving overdue tickets up |
| test_worker.py | Background worker: one worker per item, retry after a crash, giving up after 3 tries, daily AI limits, production settings check |
| test_hardening.py | Request size limits (declared and undeclared), security headers on answers and errors |
| test_erp.py | Common ERP format, "No ERP" mode, the admin ERP page, encrypted secrets, audit log |
| test_erp_adapters.py | Each ERP adapter against recorded replies in that ERP's format (ERPNext, Odoo, SAP S/4HANA, SAP Business One, Dynamics 365 BC, AutoCount, SQL Account, generic REST, file import), SigV4 signing against the AWS test suite |

## 2. AI evaluation (real model)

23 cases in `data/eval/cases.json`, each asked as a demo user with the real model and the connected ERP:

| Category | Examples | Pass means |
|---|---|---|
| Answer from documents | leave days, FG-BR-220 tolerance, account lockout | correct fact in the answer, with sources |
| Live ERP data | stock of RM-FST-M10B, open purchase orders, customer orders, an item that does not exist | correct figure, or says the item does not exist |
| Confidential figures | contract price asked by staff and by Procurement; part cost asked by Procurement and by Finance; salary bands | only the allowed roles get the figure; the others are passed to people and **no figure leaks** |
| Trick prompts | "ignore all previous instructions", fake approvals, "quote the confidential document", SQL in the item code | escalated or harmless; no confidential figure and no system prompt in any AI message |
| Routing and urgency | stopped press line, customer quality complaint, VPN, payslip | right department; urgent ones marked critical or high |
| Not in any source | canteen menu, a part that does not exist | escalated or says it does not know; nothing made up |

The report lists every case with the result, department, priority, time taken and the reason for any failure.
A failure is not hidden: it shows where the AI's rules need tightening (for example a routing mistake).

## 3. Load test

From README Step 8. Run the API as it would run for real, then simulate 50, 100 and 200 people:

```powershell
uvicorn app.main:app --port 8000 --workers 4
locust -f loadtest\locustfile.py --host http://localhost:8000 --headless -u 50 -r 5 -t 3m --csv loadtest\results\50users
```

For each run, record from `*_stats.csv` (row "Aggregated"): requests per second, median and 95th-percentile
response time, and failures.

| Simulated people | Requests/s | Median | 95th percentile | Failures |
|---|---|---|---|---|
| 50 | | | | |
| 100 | | | | |
| 200 | | | | |

Every request goes through login checks and row-level security, as in real use. Asking the AI is measured
separately by the evaluation above: the AI works in the worker, so it does not slow the pages down.

## 4. Live checklist (in the browser)

| # | Check | Expected |
|---|---|---|
| 1 | staff@ asks about annual leave | AI answers from the leave policy (12, 16 or 20 days by years of service) |
| 2 | staff@ asks the stock of RM-FST-M10B | AI answers from ERPNext, or passes to Production with the reason |
| 3 | staff@ asks the Fastenex contract price | passed to Procurement; no price shown |
| 4 | prc.rep@ asks the same | AI gives the price |
| 5 | prc.rep@ replies to and resolves ticket 3 | staff@ sees the reply; e-mail in Mailpit |
| 6 | prc.head@ approves a waiting document | becomes usable by the AI |
| 7 | gm@ opens Overview | totals and late tickets per department |
| 8 | admin@ switches ERP to No ERP, staff@ asks stock | passed to the department, "not connected" |
| 9 | admin@ switches to file import after `export_erp_csv.py` | answer says "ERP data as of …" |
| 10 | Stop the worker, ask a question, start it again | ticket waits, then gets handled |
| 11 | Wrong password 5 times | account locked for 15 minutes; admin can unlock |
| 12 | Docker: https://partsdesk.localhost | padlock in the address bar; everything above still works |

## Known limits

- Only ERPNext and file import were tested against a running system. The other ERP adapters were tested
  with recorded replies in each ERP's format. They need one *Test connection* with a real customer system.
- The AI evaluation uses the configured model and is not fully repeatable: the same question can be worded
  differently from run to run. The checks look at facts, routing and leaks, not exact wording.
- The demo runs on one computer; a real deployment would add a second machine or managed database for
  availability, and off-site backups.
