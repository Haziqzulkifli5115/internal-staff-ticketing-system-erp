# PartsDesk database

PostgreSQL 16 with pgvector. Built by the files in `db/migrations`, applied by `backend/scripts/migrate.py`.

## Tables

```mermaid
erDiagram
    departments ||--o{ users : "has"
    departments ||--o{ documents : "owns"
    departments ||--o{ tickets : "handles"
    users ||--o{ tickets : "asks"
    users ||--o{ access_grants : "receives"
    users ||--o{ user_sessions : "logs in"
    users ||--o{ auth_tokens : "verifies / resets"
    documents ||--o{ document_chunks : "split into"
    documents ||--o{ document_allowed_users : "restricted to"
    tickets ||--o{ ticket_messages : "conversation"
    tickets ||--o{ ticket_events : "timeline"
    ticket_messages ||--o{ ticket_sources : "based on"
    tickets ||--o{ email_outbox : "notifies"
```

| Table | What it holds |
|---|---|
| `departments` | Engineering, Production, Quality, Procurement, Finance, HR, IT, Management |
| `users` | Login, role, department, lockout counter, e-mail verified or not. `sso_subject` for company single sign-on (Scenario A) |
| `auth_tokens` | One-time links for e-mail verification and password reset (hash only) |
| `user_sessions` | Logged-in devices (refresh token hash). Revoking a row logs that device out |
| `access_grants` | Extra access for a project, with an end date. Never opens restricted documents |
| `sla_policies` | Response and resolve times per priority (critical 2 h / 8 h ... low 24 h / 120 h) |
| `documents` | Department documents: sensitivity, technical or not, approval status, source (upload, ticket answer, SharePoint, Google Drive), file hash to stop duplicates |
| `document_allowed_users` | Named people who may open a restricted document |
| `document_chunks` | Pieces of each document with a 1536-number embedding (HNSW index) and a keyword index, for hybrid search |
| `tickets` | The question, department, priority, status, assignee, AI confidence, response deadline, escalation level |
| `ticket_messages` | The conversation; `is_internal` notes are hidden from the requester |
| `ticket_sources` | What each answer was based on: a document passage or an ERP record |
| `ticket_events` | Timeline: created, classified, escalated, assigned, reminded ... |
| `email_outbox` | Outgoing e-mail, sent by a background worker so a mail outage never loses an escalation |
| `audit_log` | Who did what. Add-only: a trigger and the missing UPDATE/DELETE rights stop any change |

Every text column has a length limit and e-mail columns have a format check, so malformed or oversized input is
refused by the database even if it gets past the backend.

## Access rules (row-level security)

Two logins:

| Login | Used for | Row-level security |
|---|---|---|
| `partsdesk` (owner, `DB_USER`) | `migrate.py` only | Does not apply (superuser) |
| `partsdesk_app` (`APP_DB_USER`) | The backend, workers and tests | Always applies |

For each request the backend opens a transaction and sets `app.user_id` (`backend/app/db.py`, `user_db()`).
The database looks up that user's role and department itself, so the backend cannot claim a role by mistake.
Background work (AI agent, e-mail worker, sign-up) uses `system_db()`, which sets `app.role = 'system'`.
With nothing set, every protected table looks empty.

### Documents

| | Staff | Engineer | Dept Rep | Dept Head | Management | Admin |
|---|---|---|---|---|---|---|
| General | Yes | Yes | Yes | Yes | Yes | Yes |
| Department, technical | Own dept | Any dept | Own dept | Own dept | Yes | - |
| Department | Own dept | Own dept | Own dept | Own dept | Yes | - |
| Confidential | - | - | Own dept | Own dept | Yes | - |
| Restricted | Named people only, whatever their role |||||
| Not yet approved | - | - | Own dept | Own dept | - | - |
| Upload | - | - | Own dept | Own dept | - | - |
| Approve (AI may use it) | - | - | - | Own dept | - | - |

A live `access_grants` row adds a department's documents up to `department` or `confidential` level.
`document_chunks` follow their document, so the AI search only finds what the person asking may read.

### Tickets

| | Who |
|---|---|
| See | The requester, the assignee, the department's reps and head, management. Admin: counts only (`ticket_status_summary()`) |
| Open | Anyone logged in, in their own name, with no priority or assignee (the AI sets those) |
| Change | Department staff: anything except requester, question and number (they may re-route). Requester: only accept the answer, ask for a person (`escalated`), resolve or close |
| Internal notes | Written and read by the department's reps and head, and management |
| AI answers and sources | Written only by the system |

All of this is tested in `backend/tests/test_access_rules.py`.
