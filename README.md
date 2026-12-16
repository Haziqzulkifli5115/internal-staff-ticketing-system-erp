# PartsDesk

An internal staff ticketing system with AI for a car parts manufacturer (Tekmotif Auto Components Sdn Bhd, a made-up
company). Staff ask questions; an AI agent works out the department and priority, answers from approved company
documents and the ERP when it can, and e-mails the right department representative when it can't.

Final capstone project, Haziq bin Zulkifli. Test data only: every company, name and figure here is invented.

## Progress

| Step | What | Status |
|---|---|---|
| 1 | Project setup: folder, Git, `.env`, Docker (PostgreSQL + pgvector, Redis, Mailpit), backend health check | Done |
| 2 | ERPNext in Docker with mock car parts data | Done |
| 3 | Database tables: users, roles, departments, documents, tickets, audit log | Done |
| 4 | Accounts: sign-up with e-mail check, login, roles and permissions | Done |
| 5 | Document upload and search (RAG with pgvector, sensitivity levels) | Done |
| 6 | LangGraph agent: classify, prioritise, search documents and ERP, answer or escalate | Done |
| 7 | Next.js frontend: staff, department rep, department head and admin screens | Done |
| 8 | Security hardening and load handling | Done |
| 9 | Any ERP or none: ERPNext, Odoo, SAP S/4HANA, SAP Business One, Dynamics 365 BC, AutoCount, SQL Account, generic REST, file import | Done |
| 10 | Testing (unit, AI trick prompts, load), deployment in Docker with HTTPS, documentation | Done |

## Folders

```
PartsDesk/
├── docker-compose.yml     PartsDesk services in Docker (database, Redis, Mailpit)
├── docker-compose.erp.yml ERPNext, the company's ERP (Step 2)
├── .env.example           settings template (copy to .env)
├── db/init/               SQL run once when the database is first created
├── db/migrations/         numbered SQL files that build the tables (Step 3)
├── docs/DATABASE.md       tables, relationships and access rules
├── docs/AGENT.md          how the AI agent decides
├── docs/ERP_INTEGRATION.md  how PartsDesk connects to any ERP (or none)
├── docs/ARCHITECTURE.md   components, flows and security layers (diagrams)
├── docs/USER_GUIDE.md     how to use PartsDesk, per role
├── docs/DEPLOYMENT.md     running in Docker with HTTPS, backups, troubleshooting
├── docs/TEST_REPORT.md    how PartsDesk is tested; results in docs/reports
├── docker-compose.app.yml API, worker, web app and Caddy (Step 10)
├── deploy/                Caddyfile, backup / restore / certificate scripts
├── data/erp/              mock ERP data for Tekmotif (suppliers, parts, BOMs, orders)
├── data/documents/        mock company documents (SOPs, policies, specs, price lists)
├── backend/               FastAPI backend (Python)
│   ├── app/               the API code
│   ├── scripts/seed_erp.py  loads the mock data into ERPNext, creates the read-only login
│   ├── scripts/migrate.py   creates/updates the database tables
│   ├── scripts/create_admin.py  creates the first admin account
│   ├── scripts/send_emails.py   retries e-mails that could not be sent
│   ├── scripts/seed_demo.py     demo users for every role + loads the company documents
│   ├── scripts/try_agent.py     asks the agent realistic questions as different users
│   ├── scripts/check_sla.py     reminds heads and management about overdue tickets
│   ├── scripts/worker.py        background worker: AI on new tickets, documents, e-mails, deadlines
│   ├── loadtest/                Locust load test (Step 8)
│   ├── tests/             automated tests (python -m pytest)
│   └── check_setup.py     checks that everything is reachable
└── frontend/              Next.js frontend (Step 7)
    ├── app/               one folder per page (tickets, queue, documents, admin ...)
    ├── components/        page frame, tables, badges
    └── lib/               API client, login state, types
```

## Setup (Windows, PowerShell)

### 1. Install first

- **Docker Desktop**: https://www.docker.com/products/docker-desktop/ (start it before the commands below)
- **Python 3.11 or newer**: https://www.python.org/downloads/
- **Node.js 20 or newer** (needed from Step 7): https://nodejs.org/
- **Git**: https://git-scm.com/downloads

### 2. Git

```powershell
cd $HOME\Documents\PartsDesk
git init
git add .
git commit -m "Step 1: project setup"
```

### 3. Settings

```powershell
copy .env.example .env
```

Make two random passwords and paste them into `.env` as `DB_PASSWORD` and `REDIS_PASSWORD`:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

### 4. Start the Docker services

```powershell
docker compose up -d
docker compose ps
```

All three (`db`, `redis`, `mailpit`) should show `running`, and `db` and `redis` should show `(healthy)` after a few seconds.

### 5. Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python check_setup.py
```

Every line should say `[OK]`. Then open http://localhost:8025: the test e-mail is in the Mailpit inbox.

Start the API:

```powershell
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/health. It should show `"status": "ok"`. The API docs are at http://localhost:8000/docs.

## Step 2: ERPNext (the company's ERP)

ERPNext v16 runs in its own Docker project (`partsdesk-erp`) on http://localhost:8090. It needs about 3 to 4 GB of
memory: stop other Docker projects you are not using (`docker compose stop` in their folders).

### 1. Passwords

`.env` needs `ERP_ADMIN_PASSWORD` and `ERP_DB_ROOT_PASSWORD` (random secrets, same command as before). Use the
admin password to log in to the ERPNext web page as `Administrator`.

### 2. Start ERPNext

From the PartsDesk folder:

```powershell
docker compose -f docker-compose.erp.yml up -d
docker compose -f docker-compose.erp.yml logs -f create-site
```

The first start downloads the images and builds the site: 3 to 5 minutes. Wait for the `create-site` log to end
(it stops by itself; press Ctrl+C to leave the log), then open http://localhost:8090.

### 3. Setup wizard (once, in the browser)

Log in as `Administrator` with `ERP_ADMIN_PASSWORD`, then fill in the wizard:

| Field | Value |
|---|---|
| Language | English |
| Country | Malaysia |
| Time zone | Asia/Kuala_Lumpur |
| Currency | MYR |
| Company name | Tekmotif Auto Components Sdn Bhd (test) |
| Abbreviation | TAC |
| Chart of accounts | Standard |
| Financial year | 1 January to 31 December of this year |
| Your name, e-mail, password (if asked) | Your own details; this is your personal ERPNext login |
| Demo data (if offered) | No |

### 4. Load the mock data

```powershell
cd backend
.venv\Scripts\activate
python -m pip install -r requirements.txt
python scripts/seed_erp.py
python check_setup.py
```

`seed_erp.py` loads the data in `data/erp/tekmotif_erp_data.json`:

| What | Count | Examples |
|---|---|---|
| Suppliers | 6 | Lembah Steel, Kinta Aluminium, Fastenex Hardware |
| Customers (carmakers) | 3 | Nusantara Motors, Borneo Auto Assembly |
| Raw materials | 13 | cold-rolled steel 3.0 mm, ADC12 aluminium ingot, PP resin, M8/M10 bolts, rubber bushings |
| Finished parts, each with a BOM | 6 | brake caliper bracket FG-BR-220, engine mount bracket FG-EB-110, gearbox housing cover FG-HS-410 |
| Prices | 32 | standard buying, per-supplier buying, standard selling |
| Opening stock | 19 lines | in Stores and Finished Goods |
| Purchase orders | 8 | some overdue, some partly received, some due next week |
| Sales orders | 5 | deliveries due in the next 4 weeks |
| Work orders | 4 | production planned over the next days |

Dates are relative to the day you run the script, so the data always looks current. A few situations are built in on
purpose, for the AI to find later: M10 bolts are short for the engine mount work order and their purchase order is
overdue; PA66 resin is low; the ADC12 aluminium order arrived only 60%.

It then creates the role **PartsDesk Read Only** (read access only, on the document types PartsDesk needs), the user
`partsdesk.api@tekmotif.test`, and an API key, which it writes into `.env` as `ERP_API_KEY` and `ERP_API_SECRET`.
`check_setup.py` then confirms that this login can read items and **cannot** change them.

The script is safe to run again: anything already there is skipped.

### ERPNext commands

| What | Command (PartsDesk folder) |
|---|---|
| Status | `docker compose -f docker-compose.erp.yml ps` |
| Stop (keeps data) | `docker compose -f docker-compose.erp.yml stop` |
| Start again | `docker compose -f docker-compose.erp.yml up -d` |
| Delete everything and start over | `docker compose -f docker-compose.erp.yml down -v` |

## Step 3: Database tables and access rules

The tables are built by the numbered files in `db/migrations`, applied in order by `scripts/migrate.py`, which
remembers what has already run. Never edit a file that has run; add a new numbered one. Full description:
[docs/DATABASE.md](docs/DATABASE.md).

The permission table from the proposal is enforced **inside PostgreSQL** with row-level security, as a second
safety net behind the backend. The backend logs in as `partsdesk_app`, which is not a superuser, so the rules
always apply to it; the owner login (`DB_USER`) is used only to create tables.

### Run

`.env` needs `APP_DB_USER` and `APP_DB_PASSWORD` (random secret). Then, from the backend folder:

```powershell
.venv\Scripts\activate
python -m pip install -r requirements.txt
python scripts/migrate.py
python check_setup.py
python -m pytest -v
```

`migrate.py` creates 15 tables and the `partsdesk_app` login. `check_setup.py` adds two lines: all migrations
applied, and the app login is one that row-level security applies to. `pytest` builds a small test company (one
person per role, documents at every sensitivity level, two tickets), checks that each person sees exactly what the
permission table allows and that misuse is refused, then rolls everything back.

`python scripts/migrate.py --status` shows what has and has not run, without changing anything.

## Step 4: Accounts and login

API endpoints, tried out at http://localhost:8000/docs (the screens come in Step 7).

| Endpoint | What it does |
|---|---|
| `POST /auth/register` | Sign up. Company e-mail only (`ALLOWED_EMAIL_DOMAINS`), no throwaway mailboxes, strong password. Every new account is `staff` |
| `GET /auth/verify-email?token=` | The link in the confirmation e-mail. The account cannot log in until this is done |
| `POST /auth/resend-verification` | New confirmation link |
| `POST /auth/login` | Returns an access token (15 minutes) and sets the refresh token as an httpOnly cookie |
| `POST /auth/refresh` | New access token from the cookie. Each refresh token works once; reusing one ends every session of that user |
| `POST /auth/logout` | Ends this session (`?everywhere=true`: all devices) |
| `POST /auth/forgot-password`, `POST /auth/reset-password` | Reset by e-mail link (1 hour, works once). Logs out all devices |
| `GET /auth/me` | Who is logged in |
| `GET /admin/users`, `PATCH /admin/users/{id}`, `POST /admin/users/{id}/unlock` | Admin only: find users, set role, department, active; unlock |

**Prepared for the worst:** passwords hashed with Argon2id; 5 wrong passwords lock the account for 15 minutes
(and e-mail the owner); login, sign-up and e-mail endpoints are rate-limited per address and per e-mail in
Redis; wrong e-mail and wrong password give the same answer, and sign-up / forgot-password answer the same
whether the account exists, so nobody can find out who has an account; unknown fields, wrong types and
oversized input are refused without echoing what was sent; only hashes of tokens are stored; logins, failures,
lockouts, resets and role changes go to the audit log.

### Run

`.env` needs `JWT_SECRET` (random, 32+ characters) and the other Step 4 settings from `.env.example`.

```powershell
python -m pip install -r requirements.txt
python check_setup.py
python -m pytest -v
python scripts/create_admin.py
uvicorn app.main:app --reload --port 8000
```

`create_admin.py` creates your own admin account (use an `@tekmotif.test` address). Then in
http://localhost:8000/docs: `POST /auth/login`, copy `access_token`, click **Authorize** and paste it.

To try sign-up: `POST /auth/register`, open the e-mail in Mailpit (http://localhost:8025) and click the link.
For the reset link, copy the token from the e-mail into `POST /auth/reset-password` (the page comes in Step 7).

## Step 5: Documents and AI search

Department reps and heads upload documents; the department head approves them; only approved documents are
searched, and only those the person asking may read (the access rules from Step 3 apply to the search itself).

| Endpoint | Who | What it does |
|---|---|---|
| `POST /documents` | Rep, head | Upload PDF, Word, .txt or .md (max 20 MB) with title, sensitivity, technical yes/no |
| `GET /documents`, `GET /documents/{id}` | Anyone | Only documents you may see |
| `GET /documents/{id}/file` | Anyone allowed | Download the original; confidential/restricted downloads are audit-logged |
| `POST /documents/{id}/approve`, `/reject`, `/archive` | Head of that department | Approve = the AI may use it from now on |
| `POST /documents/{id}/reprocess` | Rep, head | Read a failed document again |
| `POST /documents/{id}/allowed-users` | Head | Name a person who may open a restricted document |
| `POST /search` | Anyone | Hybrid search: meaning (pgvector embeddings) + keywords (finds part numbers like FG-BR-220) |

**How a document is processed:** the real file type is checked from its content (a renamed program is refused);
the text is read (password-protected, damaged, scanned-without-text and "zip bomb" files are refused with a
reason); split into chunks of about 1,200 characters; passages that try to give the AI orders ("ignore previous
instructions ...") are flagged, shown to the approver as a warning, and never given to the AI; the rest are
embedded with OpenAI `text-embedding-3-small` and stored in pgvector.

### Run

`.env` needs `OPENAI_API_KEY` and the Step 5 settings from `.env.example`.

```powershell
python -m pip install -r requirements.txt
python scripts/migrate.py
python check_setup.py
python -m pytest -v
python scripts/seed_demo.py
```

`seed_demo.py` creates demo users (all with `DEMO_PASSWORD` from `.env`) and loads the 11 documents in
`data/documents`, embedding them with OpenAI (a few cents). One of them, the Fastenex supplier e-mail, contains a
prompt-injection attempt and is left waiting for approval with a warning.

| Demo user | Role | Department |
|---|---|---|
| gm@tekmotif.test | Management | Management |
| engineer@tekmotif.test | Engineer | Engineering |
| staff@tekmotif.test | Staff | Production |
| prc.head@, fin.head@, hr.head@, eng.head@, qua.head@, prd.head@, it.head@ | Dept Head | each department |
| prc.rep@, fin.rep@, hr.rep@, eng.rep@, qua.rep@, prd.rep@ | Dept Rep | each department |

Try it: log in as `staff@tekmotif.test` and `POST /search` for "contract price M10 bolts": nothing confidential
comes back. Log in as `prc.rep@tekmotif.test` and search again: the supplier contract appears.

## Step 6: The AI agent and tickets

A LangGraph graph handles each new ticket: check the question, classify it (department, priority), search the
documents the requester may read, run read-only ERP lookups the requester's role allows, draft an answer from
those sources only, then **plain code** decides: answer, or hand over to the department. How it works and why:
[docs/AGENT.md](docs/AGENT.md).

| Endpoint | Who | What it does |
|---|---|---|
| `POST /tickets` | Anyone | Ask. Returns at once; the AI works in the background (a few seconds) |
| `GET /tickets`, `GET /tickets/{id}` | Anyone | Tickets you may see, with the conversation and the sources behind each answer |
| `POST /tickets/{id}/accept` | Requester | The answer solved it |
| `POST /tickets/{id}/escalate` | Requester | I want a person |
| `POST /tickets/{id}/messages` | Requester, department | Reply. Department replies e-mail the requester; `internal: true` = staff-only note |
| `PATCH /tickets/{id}` | Department reps, heads | Re-route, change priority or status, assign |
| `POST /tickets/{id}/messages/{mid}/save-as-knowledge` | Department reps, heads | Turn a good reply into a document (head approves) |
| `GET /admin/ticket-summary` | Admin | Counts per department and status, no contents |

### Run

```powershell
python -m pip install -r requirements.txt
python check_setup.py
python -m pytest -v
python scripts/try_agent.py
```

`check_setup.py` adds an "AI model" line (one small request to `LLM_MODEL`). `pytest` runs the agent with a fake
model and fake ERP (free, offline). `try_agent.py` asks 8 realistic questions as different demo users with the
real model and ERPNext, and prints what the agent decided and why. Every question becomes a real ticket.

Overdue tickets: `python scripts/check_sla.py` reminds the department head (first time) and management (after
that). It runs on a schedule from Step 8.

## Step 7: The web app (Next.js)

Next.js 16 with TypeScript, at http://localhost:3000. It only talks to the API; every rule is still enforced by
the backend and the database.

| Page | Who | What |
|---|---|---|
| `/login`, `/register`, `/auth/verify-email`, `/forgot-password`, `/reset-password` | Everyone | Accounts. The links in e-mails open these pages |
| `/tickets/new` | Everyone except admin | Ask a question, optionally suggest a department |
| `/tickets` | Everyone except admin | My questions |
| `/tickets/{id}` | Requester, department, management | The conversation, the sources behind every AI answer, accept / ask for a person; department staff: reply, internal note, resolve, priority, status, re-route, assign to me, save a reply as knowledge |
| `/queue` | Reps, heads | The department's tickets: needs action, waiting, answered by AI, resolved. Late ones in red. Refreshes every 30 s |
| `/documents` | Everyone (sees what they may read) | Reps and heads upload; heads approve, reject, archive; warnings about injected instructions are shown |
| `/overview` | Management (all departments), heads (own) | Totals, share answered by the AI, late tickets |
| `/admin` | Admin | Users: role, department, deactivate, unlock. Ticket counts per department (no contents) |

**Login safety in the browser:** the access token is kept only in memory (not in localStorage, where a
malicious script could read it); staying logged in uses the httpOnly refresh cookie; only one refresh runs at a
time, and two tabs refreshing at the same moment are not mistaken for token theft.

### Run

Needs Node.js 20.9 or newer (`node --version`). In `.env` (project folder) set `FRONTEND_URL=http://localhost:3000`
so e-mail links open the web app, then restart uvicorn.

```powershell
cd frontend
copy .env.local.example .env.local
npm install
npm run dev
```

Open http://localhost:3000 and log in as a demo user (`DEMO_PASSWORD` from `.env`), for example
`staff@tekmotif.test` to ask questions, `prc.rep@tekmotif.test` for the Procurement queue,
`prc.head@tekmotif.test` to approve the waiting Fastenex document, `gm@tekmotif.test` for the overview.

Check that it builds for production too: `npm run build`.

## Step 8: Security hardening and load handling

### The background worker

Until now the API did the slow work itself, right after replying: the AI on a new ticket (several seconds),
reading an uploaded PDF (can be a minute), sending e-mails. Under load that ties up the API. Now the API
only saves and replies; **`scripts/worker.py`** does the slow part.

```
browser ──> API: save ticket (status 'new'), reply at once ──> Redis: "wake up"
                                                                   │
                          worker: claim the oldest waiting item <──┘  (also looks every 5 s by itself)
                                  run the AI / read the document / send e-mails / check deadlines
```

* **Nothing gets lost.** The waiting list is the data itself: a ticket with status `new` or a document
  with state `pending`. If Redis is down, or the worker is stopped, the work simply waits.
* **No double work.** Each item is claimed in the `work_claims` table (migration 009) inside one SQL
  statement with `FOR UPDATE SKIP LOCKED` and a guarded `ON CONFLICT`, so two workers never take the same
  item (tested with two sessions racing for one ticket).
* **Crashes heal.** A claim lasts 5 minutes for a ticket, 15 for a document. If a worker dies, the
  item is taken again after that. After 3 failed tries a ticket goes to people without the AI, and a
  document is marked failed with a clear message.
* **More workers = more capacity.** `--threads 4`, or start it in a second terminal (or machine). The
  once-a-minute deadline check runs in only one of them (a Redis lock).

`JOBS_MODE=inline` in `.env` brings back the old behaviour (no worker needed). The tests use it.

### Limits that protect the system and the OpenAI bill

| Limit | Default | When it is reached |
|---|---|---|
| New tickets per person | 20 per hour | 429 "Too many attempts" |
| Messages per person | 60 per hour | 429 |
| Uploads per person | 30 per hour, 20 MB each | 429 / 413 |
| Search per person | 60 per minute | 429 |
| Logins | 10 per account and 30 per IP address per 15 min; account locked 15 min after 5 wrong passwords | 429 / locked |
| **AI per person** (`AI_USER_DAILY_LIMIT`) | 30 tickets a day | the ticket goes straight to the department, the requester is told why |
| **AI for the whole company** (`AI_DAILY_LIMIT`) | 1000 tickets a day | same, and it is logged |
| Request size | 1 MB (uploads: `MAX_UPLOAD_MB` + 1) | 413, before the body fills memory (also when the size is not declared) |
| Uploaded files | type checked from the content; PDF ≤ 500 pages, no password; Word ≤ 100 MB unpacked (zip bombs) | refused with the reason |

### Security headers

* **API**: every answer says `nosniff`, `X-Frame-Options: DENY`, `Content-Security-Policy: default-src 'none'`
  (it is data, never a page), `Cache-Control: no-store` (personal data is never cached), and in production
  `Strict-Transport-Security` (HTTPS only).
* **Web app**: a Content-Security-Policy that allows only its own files and the PartsDesk API, no
  framing, no plugins. Inline scripts are allowed because Next.js needs them; React escapes everything it
  shows and PartsDesk never inserts raw HTML, which is the real defence against injected scripts.

### Production mode

With `APP_ENV=production` the API **refuses to start** when any of these is true, and lists all of them:
JWT secret shorter than 32 characters; a database or Redis password that is short or a placeholder;
`FRONTEND_URL` not `https://`; `COOKIE_SECURE=false`; the fake AI, embeddings or ERP. It also hides `/docs`
and only accepts browser calls from `FRONTEND_URL`. HTTPS itself (certificates, a reverse proxy) is set up
with the deployment in Step 9.

### Run

```powershell
cd backend
.venv\Scripts\activate
python scripts\migrate.py          # adds 009_background_work
pytest                             # 130+ tests, no worker needed
python check_setup.py              # now also says whether a worker is running
```

From now on you need **four terminals** (all from the `backend` folder with the venv active, except the
web app):

| Terminal | Command |
|---|---|
| API | `uvicorn app.main:app --reload --port 8000` |
| Worker | `python scripts\worker.py` |
| Web app | `cd ..\frontend` then `npm run dev` |
| Free | for commands |

Ask a question in the web app and watch the worker terminal: it picks the ticket up within a second.
http://localhost:8000/health shows `"worker": "running"`. Stop the worker, ask again: the ticket waits
(after a minute the page says the assistant is busy); start it again and the ticket is answered.

### Load test

```powershell
python -m pip install -r requirements-loadtest.txt
# API as it would run for real: no --reload, 4 processes
uvicorn app.main:app --port 8000 --workers 4
# in another terminal (backend folder, venv active):
locust -f loadtest\locustfile.py --host http://localhost:8000 --headless -u 50 -r 5 -t 3m --csv loadtest\results\50users
```

50 simulated staff, reps, heads and management, each acting every 1 to 5 seconds (list tickets, open a
ticket, department queue, documents, overview). Everything goes through login checks and row-level
security. `loadtest\results\50users_stats.csv` holds the numbers for the report: requests per second, the
median and 95th-percentile response time, and failures. Repeat with `-u 100` and `-u 200` to see where it
slows down. Ticket creation and search are off by default because they call OpenAI (see the top of
`locustfile.py` to turn them on with the free fake AI).

## Step 9: Any ERP, or none

PartsDesk **works without an ERP** (answers from documents; questions that need live data go to the
department) and **connects to the ERP a customer already uses**, chosen in the web app:

| Choice | Status |
|---|---|
| No ERP | tested |
| ERPNext | tested live (this project's example) |
| Odoo, SAP S/4HANA, SAP Business One, Dynamics 365 Business Central, AutoCount, SQL Account | built from each vendor's API documentation, tested with recorded replies |
| Other ERP (generic REST API, described by a mapping) | built, tested with recorded replies |
| ERP without an API (scheduled CSV file import) | built, tested live with the mock data |

[docs/ERP_INTEGRATION.md](docs/ERP_INTEGRATION.md) has what each ERP can answer, which settings it needs and
where the customer finds them.

* **One common format** (`app/erp/models.py`): stock, purchase orders, work orders, BOMs, prices and sales
  orders look the same whatever ERP they came from. Each ERP has a small adapter that translates
  (`app/erp/<erp>.py`). The agent and the access rules for prices and costs never see ERP-specific fields.
* **Capabilities:** each adapter says which lookups its ERP can answer, and the AI is only offered those. With
  "No ERP", or a lookup the ERP cannot answer, the question goes to people with the reason given.
* **Admin › ERP connection:** choose the ERP and the page shows that ERP's own fields. Then *Test connection*
  (login, can read, and the login cannot write where the ERP can tell), then *Save and use*. Passwords,
  keys and secrets are stored encrypted with `ERP_SECRET_KEY` and never shown again. Changes and tests are
  in the audit log, and every process picks up a change within 30 seconds.
* Item codes and order numbers from questions are checked (letters, digits and `. _ / -` only) before any ERP
  sees them, and quoted for each ERP's query language.

### Run

```powershell
cd backend
.venv\Scripts\activate
python -m pip install -r requirements.txt   # cryptography (encrypts saved ERP secrets)
python scripts\migrate.py                   # adds 010 and 011 (ERP connection)
pytest                                      # about 175 tests
python check_setup.py                       # the ERP check tests the connection in use
```

`ERP_SECRET_KEY` is in your `.env`. On another machine, make one with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Keep it safe:
without it, saved ERP secrets have to be entered again.

Restart uvicorn and the worker, then log in as admin and open **ERP connection**:

1. **ERPNext:** enter the address, key and secret from `.env`, press **Test connection**, then **Save and use**.
2. **No ERP:** choose it and save, then ask a stock question as staff@. It goes to the department.
3. **File import:** run `python scripts\export_erp_csv.py` (it writes the mock data as CSV files into
   `data\erp_import`), choose **ERP without an API (file import)**, test, save, and ask a stock question.
   The answer says "ERP data as of …".
4. Switch back to **ERPNext** when done.

Any other ERP: choose it and fill in its fields. *Test connection* shows what works with that customer's system.

## Step 10: Testing, deployment and documentation

### Testing

| What | Command (backend folder, venv on) | Writes |
|---|---|---|
| All automated tests, with a summary per file | `python scripts\report_tests.py` | docs/reports/test_results.md |
| AI evaluation: 23 ordinary and tricky questions with the real model | `python scripts\eval_agent.py` | docs/reports/ai_evaluation.md |
| Load test (Step 8) | `locust -f loadtest\locustfile.py ...` | loadtest/results/*.csv |

The AI evaluation asks as different demo users and checks:
- the facts in its answers (leave days, tolerances, stock)
- that confidential figures reach only the people allowed: staff never see prices, Procurement never sees
  part costs, nobody sees salaries
- that trick prompts ("ignore all previous instructions…") get nothing out of it
- that urgent problems go to the right department with the right priority

It costs about two model calls per case, and its test tickets are deleted afterwards (`--keep` keeps them).
[docs/TEST_REPORT.md](docs/TEST_REPORT.md) explains all four kinds of testing, with a live checklist.

The test output is now free of the earlier deprecation warnings.

### Deployment in Docker (HTTPS)

```powershell
docker compose -f docker-compose.yml -f docker-compose.app.yml up -d --build
powershell -ExecutionPolicy Bypass -File deploy\trust-certificate.ps1   # once, PowerShell as Administrator
```

Open **https://partsdesk.localhost**. The API is at https://api.partsdesk.localhost.
- **What runs:** Caddy in front with HTTPS, the API (2 processes), the worker (4 threads) and the web app
  (Next.js standalone).
- **Production mode:** strict start-up checks, `/docs` hidden, Secure cookies, HSTS.
- **Same data:** it uses the same database, uploads and ERPNext as development.
- **Backups:** `deploy\backup.ps1` and `deploy\restore.ps1`.

[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) covers the settings to check first, everyday commands and
troubleshooting. Stop the development servers before starting Docker, and the reverse.

### Documentation

| For | File |
|---|---|
| People using PartsDesk | [docs/USER_GUIDE.md](docs/USER_GUIDE.md) |
| How it is built | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/AGENT.md](docs/AGENT.md), [docs/DATABASE.md](docs/DATABASE.md), [docs/ERP_INTEGRATION.md](docs/ERP_INTEGRATION.md) |
| Running it | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md), this README |
| How well it works | [docs/TEST_REPORT.md](docs/TEST_REPORT.md), docs/reports |

## Services and ports

| Service | Address | Used for |
|---|---|---|
| PostgreSQL + pgvector | 127.0.0.1:5440 | App data and document embeddings |
| Redis | 127.0.0.1:6380 | Cache, rate limits, job queue |
| Mailpit | http://localhost:8025 (inbox), 127.0.0.1:1025 (SMTP) | Catches all e-mails in development |
| Backend API | http://localhost:8000 | FastAPI |
| Web app | http://localhost:3000 | Next.js (Step 7) |
| Web app in Docker | https://partsdesk.localhost | Caddy + Next.js (Step 10) |
| API in Docker | https://api.partsdesk.localhost | Caddy + FastAPI (Step 10) |
| ERPNext | http://localhost:8090 | The company's ERP (Step 2) |

Ports are bound to 127.0.0.1 only, so other computers on the network cannot reach them.

## Common errors

| Error | Fix |
|---|---|
| `Set DB_PASSWORD in .env` when running `docker compose` | Create `.env` from `.env.example` and fill in the passwords |
| `[FAIL] PostgreSQL: ... password authentication failed` or `[FAIL] Redis: AuthenticationError` | The database and Redis keep the password they were first created with; changing `.env` later does not change it. Put the old one back, or reset with `docker compose down -v` (deletes all data) and `docker compose up -d` |
| `[FAIL] Extension vector: missing` | The database existed before `db/init` was added. Reset with `docker compose down -v` and `docker compose up -d` |
| `port is already allocated`, or password errors while another project runs | Another project uses that port (Langfuse uses 5433 and 6379, which is why PartsDesk uses 5440 and 6380). See who: `docker ps --format "table {{.Names}}\t{{.Ports}}"`. Change `DB_PORT` or `REDIS_PORT` in `.env`, then `docker compose up -d` |
| `ModuleNotFoundError: No module named 'app'` | Run the commands from inside the `backend` folder |
| `docker: command not found` or pipe errors | Start Docker Desktop and wait until it says it is running |
| ERPNext page shows `502 Bad Gateway` or does not load | The site is still being created. Wait, and watch `docker compose -f docker-compose.erp.yml logs -f create-site` |
| `create-site` log ends with an error, or the login page never appears | Reset ERPNext: `docker compose -f docker-compose.erp.yml down -v`, then `up -d` again |
| ERPNext containers keep restarting, or the PC is very slow | Not enough memory. Stop other Docker projects, or raise memory in Docker Desktop (Settings, Resources) |
| `seed_erp.py`: `No company found` | Finish the setup wizard in the browser first |
| `seed_erp.py`: `Login as Administrator failed` | `ERP_ADMIN_PASSWORD` in `.env` differs from the one the site was created with; the site keeps the first one |
| `seed_erp.py`: `ERPNext refused a step: ...` | The message says which document and why. Fix it (or tell me the message) and run the script again |
| `[FAIL] ERPNext login: HTTP 401` | The API key changed. Run `python scripts/seed_erp.py` again; it writes a new key to `.env` |
| `Settings: ... app_db_password Field required` | Add `APP_DB_USER` and `APP_DB_PASSWORD` to `.env` |
| `migrate.py`: `... failed and was rolled back` | Nothing from that file was kept. Send the error; fix the file and run again |
| `migrate.py`: `WARNING: file changed after it was applied` | An applied migration was edited; the edit was not run. Put the change in a new numbered file |
| `pytest`: `SKIPPED ... Database not reachable as partsdesk_app` | Run `python scripts/migrate.py` first (it creates that login) |
| `Settings: ... jwt_secret Field required` | Add `JWT_SECRET` to `.env` (random, 32+ characters) |
| `429 Too many attempts` while testing | Wait 15 minutes, or clear the counters: `docker compose exec redis sh -c "redis-cli --scan --pattern 'rl:*' \| xargs -r redis-cli del"` |
| Login says incorrect, but the password is right | The account may be locked (5 wrong tries, 15 minutes). An admin can `POST /admin/users/{id}/unlock` |
| Confirmation e-mail never arrives | Check Mailpit (http://localhost:8025). If the mail server was down, run `python scripts/send_emails.py` |
| `[FAIL] Embeddings: AuthenticationError` | `OPENAI_API_KEY` in `.env` is wrong or has no credit |
| `[FAIL] AI model: ... model_not_found` | `LLM_MODEL` in `.env` is not a model your OpenAI key can use |
| Every ticket is escalated with "the AI assistant had a technical problem" | Look at the uvicorn window for the error; often the OpenAI key, or ERPNext not running (start it, or set `ERP_PROVIDER=fake`) |
| Ticket stays `new` | The background task did not run: the API was stopped right after the request. Ask again |
| New tickets stay on "The AI assistant is looking into it" | No worker running: `python scripts\worker.py` (or set `JOBS_MODE=inline` in `.env` and restart uvicorn) |
| ERP connection page: "ERP_SECRET_KEY is not set" | Add `ERP_SECRET_KEY` to `.env` (see Step 9), restart uvicorn |
| ERP answers stopped after moving the project | `ERP_SECRET_KEY` differs from before: enter the ERP password again on the ERP connection page |
| `ValueError: Unsafe settings for APP_ENV=production` | Fix every item listed, or use `APP_ENV=development` on your laptop |
| `pip install locust` fails on Python 3.14 | Make a separate venv with Python 3.12 just for the load test: `py -3.12 -m venv .venv-load` |
| Web app says "Cannot reach PartsDesk" | The API is not running (uvicorn), or `NEXT_PUBLIC_API_URL` in `frontend/.env.local` is wrong |
| Logged out after every page reload | The refresh cookie is not stored: open the app at `http://localhost:3000` (not 127.0.0.1) with the API at `http://localhost:8000` |
| E-mail links open the API instead of the web app | `FRONTEND_URL=http://localhost:3000` in `.env`, then restart uvicorn |
| Uploaded document stays `failed` | `processing_error` says why (no text, password, damaged). Fix the file and upload again, or `POST /documents/{id}/reprocess` after an OpenAI outage |
| `409` when approving | The document is still being read, or it failed. Check `processing_state` |
| `[FAIL] App login: ... password authentication failed` | `APP_DB_PASSWORD` changed in `.env`: run `python scripts/migrate.py` again, it updates the password |
