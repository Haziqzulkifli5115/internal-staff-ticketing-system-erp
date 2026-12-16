# Automated test results

Run 2026-12-16 12:07 with `python scripts/report_tests.py` (Python 3.14.6). The tests use the real PostgreSQL database with row-level security, Redis, and stand-ins for the AI model, the embeddings and the ERP, so they are free and repeatable.

**187 passed, 0 failed, 0 skipped in 22 s.**

| Test file | What it checks | Passed | Failed | Time |
|---|---|---|---|---|
| test_access_rules.py | Row-level security: who can see and change which tickets and documents | 45 | 0 | 0.6 s |
| test_accounts.py | Sign-up, e-mail rules, passwords, login, lockout, tokens, refresh and theft detection | 37 | 0 | 7.4 s |
| test_agent.py | The AI agent: answers, escalation, confidential figures, routing, deadlines | 19 | 0 | 4.8 s |
| test_documents.py | Uploads, file checks, text extraction, chunking, hidden-instruction detection, search | 12 | 0 | 3.8 s |
| test_erp.py | Common ERP format, No ERP mode, admin ERP connection page, encrypted secrets | 20 | 0 | 3.3 s |
| test_erp_adapters.py | Each ERP adapter with recorded replies (ERPNext, Odoo, SAP, Dynamics, AutoCount, SQL Account, generic, file import) | 26 | 0 | 0.1 s |
| test_hardening.py | Request size limits and security headers | 5 | 0 | 0.1 s |
| test_routing.py |  | 9 | 0 | 0.0 s |
| test_worker.py | Background worker, claims and retries, daily AI limits, production settings check | 14 | 0 | 1.9 s |
