# PartsDesk architecture

PartsDesk is an internal help desk for Tekmotif Auto Components (a test company). Staff ask questions; an AI
agent answers from approved company documents and live ERP data when it safely can, and otherwise routes the
question to the right department with a deadline. Access control is enforced in the database itself.

## Components

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| C[Caddy]
    C --> W["Web app<br/>Next.js, React"]
    C --> A["API<br/>FastAPI"]
    A --> DB[("PostgreSQL + pgvector<br/>row-level security")]
    A --> R[("Redis<br/>cache, rate limits, wake-ups")]
    K["Worker<br/>AI agent, documents,<br/>e-mails, deadlines"] --> DB
    K --> R
    K --> L["OpenAI<br/>chat + embeddings"]
    K --> E["Customer's ERP<br/>ERPNext / Odoo / SAP / ..."]
    K --> M["Mail server<br/>(Mailpit in the demo)"]
    A -.->|wake up| R
```

| Part | Technology | Role |
|---|---|---|
| Web app | Next.js 16, React 19, TypeScript | Screens for staff, departments, management, admin. Holds the access token in memory only |
| API | FastAPI, Python | Accounts, tickets, documents, admin. Saves work and answers at once |
| Worker | Python threads, PostgreSQL as the job list | Runs the AI agent, reads uploaded documents, sends e-mails, checks deadlines every minute |
| Database | PostgreSQL 16 with pgvector | All data; document chunks with embeddings; row-level security on every table |
| Redis | Redis 7 | Rate limits, ERP answer cache, AI daily counters, worker wake-ups and heartbeat |
| AI | LangGraph agent, OpenAI chat model with structured output, text-embedding-3-small | Triage, retrieval, drafting, decision |
| ERP | One adapter per ERP (app/erp) | Read-only lookups in a common format; ERPNext tested live |
| Proxy | Caddy | HTTPS, the only entry point in Docker |

## How a question is handled

```mermaid
sequenceDiagram
    participant S as Staff (browser)
    participant A as API
    participant D as Database
    participant K as Worker
    participant AI as Agent (LLM)
    participant E as ERP
    S->>A: POST /tickets (subject, question)
    A->>D: save ticket, status "new" (as the user, under row-level security)
    A-->>S: 201 Created (immediately)
    A->>K: wake up (Redis)
    K->>D: claim the ticket (FOR UPDATE SKIP LOCKED)
    K->>AI: guard + triage (department, priority, lookups)
    K->>D: hybrid search in documents the requester AND the department may read
    K->>E: ERP lookups the requester may see (prices/costs only for allowed roles)
    K->>AI: draft an answer from those sources only
    K->>D: answer (status "ai_answered", sources) or escalate (status "escalated", deadline, e-mails)
    S->>A: polls GET /tickets/{id}
```

The agent's steps (docs/AGENT.md): **guard** (prompt-injection patterns) → **triage** → **gather** (documents +
ERP) → **draft** → **decide**. It answers by itself only when all of these hold:
- the priority is low enough
- the confidence is high enough
- the sources support the answer
- nothing confidential was needed
- no hidden instructions were found

Otherwise it escalates, and the reason is shown to the requester.

## Ticket life cycle

```mermaid
stateDiagram-v2
    [*] --> new: question asked
    new --> ai_answered: AI answers with sources
    new --> escalated: AI passes to a department
    ai_answered --> resolved: requester accepts
    ai_answered --> escalated: requester wants a person
    escalated --> in_progress: department picks it up
    in_progress --> waiting_on_requester: question back
    waiting_on_requester --> in_progress: requester replies
    escalated --> resolved
    in_progress --> resolved
    resolved --> closed
```

Deadlines come from `sla_policies` (first reply / resolve: critical 2 h / 8 h, high 4 h / 24 h, medium 8 h /
72 h, low 24 h / 120 h). The worker moves overdue tickets up to the department head, then management.

## Security layers

1. **Accounts:**
   - only company e-mail domains, with e-mail confirmation
   - Argon2id password hashes, breach and common-password checks
   - lockout after 5 failures
2. **Sessions:**
   - short-lived JWT access tokens held in memory by the browser
   - refresh token in an httpOnly, SameSite=Strict, Secure cookie
   - the refresh token is rotated on every use; a reused one is treated as theft and every session of that
     user is ended
3. **Row-level security in PostgreSQL:**
   - every request runs as the user (`app.user_id`), so a bug in the API cannot show another department's
     tickets or documents
   - the app's database login cannot bypass this
4. **AI safety:**
   - documents and questions are wrapped as data, and hidden-instruction patterns are flagged
   - restricted documents are never given to the AI
   - confidential ERP figures are fetched only for allowed roles, and only when the handling department may
     see them too
   - daily AI limits per person and per company
5. **Web:**
   - CORS limited to the web app
   - content security policy, no framing, `nosniff`, `no-store`, HSTS
   - request size limits
   - rate limits on login, sign-up, tickets, messages, uploads and search
6. **Uploads:**
   - the file type is checked from its contents
   - page and zip-bomb limits, password-protected files refused
   - files are stored outside the web root and only served to people allowed to read them
7. **ERP:**
   - read-only logins
   - secrets encrypted with `ERP_SECRET_KEY`
   - the connection test checks that the login cannot write
   - item codes are sanitised before any ERP sees them
8. **Operations:**
   - the production start-up check refuses weak settings
   - append-only audit log
   - backups (deploy/backup.ps1)

## Data model (summary)

docs/DATABASE.md has the full schema. In short:
- **Users and access:** `departments`, `users`, `user_sessions`, `auth_tokens`, `access_grants`.
- **Tickets:** `tickets`, `ticket_messages`, `ticket_sources`, `ticket_events`, `sla_policies`.
- **Documents:** `documents`, `document_allowed_users`, `document_chunks` (embedding `vector(1536)`, HNSW
  index, full-text `tsvector`).
- **Running the system:** `email_outbox`, `audit_log`, `work_claims`, `erp_connection`, `schema_migrations`.

## Where to read more

| Topic | File |
|---|---|
| Setup and each build step | README.md |
| The AI agent | docs/AGENT.md |
| Database and access rules | docs/DATABASE.md |
| ERP connections | docs/ERP_INTEGRATION.md |
| Running in Docker, backups | docs/DEPLOYMENT.md |
| Using PartsDesk | docs/USER_GUIDE.md |
| Tests and results | docs/TEST_REPORT.md |
