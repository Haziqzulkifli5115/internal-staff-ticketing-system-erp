# Running PartsDesk in Docker (with HTTPS)

Everything runs in Docker on one computer: the database, Redis, Mailpit, the API, the background worker, the web
app, and Caddy in front with HTTPS. It is the way PartsDesk would run for real, on a laptop for the demo.

```
browser ──HTTPS──> Caddy ──> web (Next.js)          https://partsdesk.localhost
                         └─> api (FastAPI, 2 processes)  https://api.partsdesk.localhost
                                ├─ db (PostgreSQL + pgvector)
                                ├─ redis
                                └─ mailpit (test inbox, http://localhost:8025)
                  worker (AI, documents, e-mails, deadlines) ── same db and redis
                  ERPNext (docker-compose.erp.yml) on this computer, port 8090
```

Only Caddy (ports 80 and 443) and the existing dev ports (database 5440, Redis 6380, Mailpit 8025) are opened,
and only to this computer (127.0.0.1). The API, worker and web app are reachable only through Caddy.

## Before the first start

1. **Docker Desktop** running.
2. **Stop the development servers** (the uvicorn, worker and `npm run dev` terminals). They would compete with
   the containers for the same work.
3. **Production settings.** Docker runs PartsDesk with `APP_ENV=production`, which **refuses to start** with
   weak settings. In `.env` check that:
   - `JWT_SECRET` is at least 32 random characters
   - `DB_PASSWORD`, `APP_DB_PASSWORD` and `REDIS_PASSWORD` are at least 16 characters and do not contain
     "password" or "change"
   - `ERP_SECRET_KEY` is set
   - `LLM_PROVIDER`, `EMBED_PROVIDER` and `ERP_PROVIDER` are not `fake`

   The address, cookie and job settings are set for Docker by `docker-compose.app.yml`; you do not change them
   in `.env`. If a password must change, see *Changing a database password* below.
4. **ERPNext** can keep running from `docker-compose.erp.yml`. The containers reach it on this computer: an
   ERP address saved as `http://localhost:8090` works unchanged.

## Start

From the PartsDesk folder:

```powershell
docker compose -f docker-compose.yml -f docker-compose.app.yml up -d --build
```

The first build takes a few minutes. It runs the database migrations, then starts the API, the worker, the
web app and Caddy. Check that everything is up:

```powershell
docker compose -f docker-compose.yml -f docker-compose.app.yml ps
```

`api` should say `healthy`, and `migrate` should have exited with code 0.

**Trust the certificate (once).** Caddy makes its own certificates for `*.localhost`. Make Windows trust
them, in PowerShell **as Administrator**:

```powershell
cd C:\Users\haziqzul\Documents\PartsDesk
powershell -ExecutionPolicy Bypass -File deploy\trust-certificate.ps1
```

Restart the browser and open **https://partsdesk.localhost**. Log in with the same accounts as before; it
is the same database. (Firefox: import `backups\caddy-root.crt` in its own certificate settings.)

## Everyday commands

| What | Command (from the PartsDesk folder) |
|---|---|
| Start / update after a code change | `docker compose -f docker-compose.yml -f docker-compose.app.yml up -d --build` |
| Stop (data is kept) | `docker compose -f docker-compose.yml -f docker-compose.app.yml stop` |
| Logs of the API / worker | `docker compose -f docker-compose.yml -f docker-compose.app.yml logs -f api worker` |
| Status | `docker compose -f docker-compose.yml -f docker-compose.app.yml ps` |
| Health | https://api.partsdesk.localhost/health (`"worker": "running"`) |
| Back to development | stop as above, then start uvicorn, worker and `npm run dev` as before |

Tip: `$env:COMPOSE_FILE = "docker-compose.yml;docker-compose.app.yml"` in a PowerShell window lets you type
just `docker compose up -d --build`, `docker compose logs -f api` and so on.

## Backups

```powershell
powershell -ExecutionPolicy Bypass -File deploy\backup.ps1
```

This writes `backups\partsdesk-YYYYMMDD-HHMM.dump` (the whole database) and `backups\uploads-….zip` (the
uploaded files), and keeps the newest 14 of each. Copy the backups folder to another disk or cloud storage too.
A backup on the same disk does not survive the disk failing. Windows Task Scheduler can run the command
daily.

**Restore** (replaces all data, asks you to type RESTORE first):

```powershell
docker compose -f docker-compose.yml -f docker-compose.app.yml stop api worker
powershell -ExecutionPolicy Bypass -File deploy\restore.ps1 backups\partsdesk-20261216-0900.dump
docker compose -f docker-compose.yml -f docker-compose.app.yml up -d
```

Keep `.env` safe as well, especially `ERP_SECRET_KEY`: without it, the saved ERP password cannot be read
and has to be entered again.

## Security in this setup

- **HTTPS only:** the login cookie is `Secure`, and the API tells browsers to use HTTPS (HSTS).
- **Production checks at start-up:** weak secrets, http addresses or test stand-ins stop the API from starting.
- **Not exposed:** `/docs` is hidden, and the API accepts browser calls only from https://partsdesk.localhost.
- **Least privilege:**
  - The containers run as ordinary users, not root.
  - The API uses the database login that row-level security applies to. Only the one-time `migrate`
    container uses the owner login.
- **Real client address:** the API reads the visitor's address from Caddy's forwarding header, so rate
  limits and the audit log record the right address.
- **Secrets stay out of images:** `.env` is never copied into an image (`.dockerignore`); the containers
  read it when they start.

## Troubleshooting

| Problem | Fix |
|---|---|
| `api` keeps restarting; logs say `Unsafe settings for APP_ENV=production` | Fix each item listed (step 3 above), then `up -d` again |
| `Bind for 127.0.0.1:443 failed: port is already allocated` | Another program uses port 443 (IIS, Skype, another proxy). Stop it, or change `127.0.0.1:443:443` in docker-compose.app.yml to e.g. `127.0.0.1:8443:443` and open https://partsdesk.localhost:8443. In that case also change `FRONTEND_URL` and the web `NEXT_PUBLIC_API_URL` to use `:8443`. |
| Browser warns "Your connection is not private" | Run `deploy\trust-certificate.ps1` as Administrator and restart the browser |
| Login works but you are logged out on every page | Open https://partsdesk.localhost exactly (not 127.0.0.1); the cookie belongs to the `.localhost` names |
| ERP answers stopped | ERPNext must be running (`docker compose -f docker-compose.erp.yml up -d`); then *Test connection* on the ERP page |
| `migrate` exited with an error | `docker compose -f docker-compose.yml -f docker-compose.app.yml logs migrate` |
| New tickets stay on "AI is working" | `logs worker`; the worker needs the API healthy first |

## Changing a database password

The database keeps the password it was created with. To change `DB_PASSWORD`, change it inside PostgreSQL
first, then in `.env`:

```powershell
docker compose exec db psql -U partsdesk -d partsdesk -c "ALTER ROLE partsdesk PASSWORD 'the-new-long-password'"
```

For `APP_DB_PASSWORD`, change it in `.env` only: the migrate step sets the app login's password to the value
in `.env` every time it runs.

## Moving to a real server later

The same files work on a Linux server with Docker. Replace the two `*.localhost` names in `deploy/Caddyfile`
with real domain names pointing at the server, and remove `local_certs`: Caddy then gets trusted certificates
from Let's Encrypt by itself. Then set `FRONTEND_URL` and the web `NEXT_PUBLIC_API_URL` to those names, open
ports 80 and 443 in the server's firewall (not 127.0.0.1), and use a real mail server instead of Mailpit.
