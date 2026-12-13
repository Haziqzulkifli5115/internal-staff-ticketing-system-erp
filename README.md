# PartsDesk

An internal staff ticketing system with AI for a car parts manufacturer (Tekmotif Auto Components Sdn Bhd, a made-up
company). Staff ask questions; an AI agent works out the department and priority, answers from approved company
documents and the ERP when it can, and e-mails the right department representative when it can't.

Final capstone project, Haziq bin Zulkifli. Test data only: every company, name and figure here is invented.

## Progress

| Step | What | Status |
|---|---|---|
| 1 | Project setup: folder, Git, `.env`, Docker (PostgreSQL + pgvector, Redis, Mailpit), backend health check | Done |
| 2 | ERPNext in Docker with mock car parts data | |
| 3 | Database tables: users, roles, departments, documents, tickets, audit log | |
| 4 | Accounts: sign-up with e-mail check, login, roles and permissions | |
| 5 | Document upload and search (RAG with pgvector, sensitivity levels) | |
| 6 | LangGraph agent: classify, prioritise, search documents and ERP, answer or escalate | |
| 7 | Next.js frontend: staff, department rep, department head and admin screens | |
| 8 | Security hardening and load handling | |
| 9 | Testing (unit, AI trick prompts, load), deployment and documentation | |

## Folders

```
PartsDesk/
├── docker-compose.yml     services that run in Docker
├── .env.example           settings template (copy to .env)
├── db/init/               SQL run once when the database is first created
├── backend/               FastAPI backend (Python)
│   ├── app/               the API code
│   └── check_setup.py     checks that everything is reachable
└── frontend/              Next.js frontend (added in Step 7)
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

## Services and ports

| Service | Address | Used for |
|---|---|---|
| PostgreSQL + pgvector | 127.0.0.1:5440 | App data and document embeddings |
| Redis | 127.0.0.1:6380 | Cache, rate limits, job queue |
| Mailpit | http://localhost:8025 (inbox), 127.0.0.1:1025 (SMTP) | Catches all e-mails in development |
| Backend API | http://localhost:8000 | FastAPI |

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
