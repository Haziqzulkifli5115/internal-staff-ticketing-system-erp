"""Setup check: is everything set up and reachable?

Run from the backend folder, with the virtual environment active and Docker running:
    python check_setup.py
"""

import smtplib
import sys
from email.message import EmailMessage

from app.config import ENV_FILE

results: list[bool] = []


def report(ok: bool, name: str, detail: str = "") -> None:
    results.append(ok)
    print(f"  [{'OK' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))


def check_erp(s) -> None:
    """The ERP connection in use (Admin > ERP connection, else .env), tested exactly like the admin page does."""
    from app.erp import registry
    if s.erp_provider == "fake":
        print("  [SKIP] ERP: ERP_PROVIDER=fake (offline test data)")
        return
    try:
        cfg = registry.load_settings()
    except Exception as error:  # noqa: BLE001
        report(False, "ERP settings", f"{type(error).__name__}: {error}")
        return
    if cfg.provider == "none":
        print("  [SKIP] ERP: no ERP connected (choose one in the web app: Admin > ERP connection)")
        return
    where = "saved in the web app" if cfg.source == "database" else "from .env"
    try:
        result = registry.build_adapter(cfg).test_connection()
    except Exception as error:  # noqa: BLE001
        report(False, f"ERP ({cfg.provider}, {where})", f"{type(error).__name__}: is it running?")
        return
    for check in result.checks:
        report(check.ok, f"ERP {check.name} ({cfg.provider}, {where})", check.detail)


def check_database(s) -> None:
    """Step 3: migrations applied, and the app login is a normal login that row-level security applies to."""
    import psycopg
    from scripts.migrate import MIGRATIONS_DIR
    with psycopg.connect(s.db_owner_conninfo) as conn:
        has_table = conn.execute("SELECT to_regclass('public.schema_migrations') IS NOT NULL").fetchone()[0]
        applied = {r[0] for r in conn.execute("SELECT filename FROM schema_migrations")} if has_table else set()
    pending = sorted(p.name for p in MIGRATIONS_DIR.glob("*.sql") if p.name not in applied)
    report(not pending, "Database tables",
           f"{len(applied)} migrations applied" if not pending
           else f"{len(pending)} not applied yet ({pending[0]} ...). Run: python scripts/migrate.py")
    if pending:
        return
    try:
        with psycopg.connect(s.db_conninfo) as conn:
            superuser, bypass = conn.execute(
                "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user").fetchone()
            visible = conn.execute("SELECT count(*) FROM tickets").fetchone()[0]
        safe = not superuser and not bypass and visible == 0
        report(safe, "App login", f"{s.app_db_user}: row-level security applies" if safe
               else f"{s.app_db_user} is a superuser or bypasses row-level security, run python scripts/migrate.py")
    except Exception as error:
        report(False, "App login", f"{type(error).__name__}: {error}. Run python scripts/migrate.py")


def check_embeddings(s) -> None:
    if s.embed_provider == "fake":
        print("  [SKIP] Embeddings: EMBED_PROVIDER=fake (offline test mode)")
        return
    if not s.openai_api_key.get_secret_value():
        print("  [SKIP] Embeddings: no OPENAI_API_KEY in .env yet")
        return
    try:
        from app.ai.embeddings import get_embedder
        vector = get_embedder().embed_query("brake caliper mounting bracket")
        ok = len(vector) == s.embed_dimensions
        report(ok, "Embeddings", f"{s.embed_model}, {len(vector)} numbers" if ok
               else f"got {len(vector)} numbers, the database expects {s.embed_dimensions}")
    except Exception as error:
        report(False, "Embeddings", f"{type(error).__name__}: {str(error)[:200]}")


def check_model(s) -> None:
    if s.llm_provider == "fake":
        print("  [SKIP] AI model: LLM_PROVIDER=fake (offline test mode)")
        return
    if not s.openai_api_key.get_secret_value():
        print("  [SKIP] AI model: no OPENAI_API_KEY in .env yet")
        return
    try:
        import time
        from app.ai.llm import get_llm
        started = time.perf_counter()
        t = get_llm().triage("Leave", "How many days of annual leave do I get?", "- HR: leave\n- IT: accounts",
                             "- stock: stock level of an item")
        report(t.department_code == "HR", "AI model",
               f"{s.llm_model} answered in {time.perf_counter() - started:.1f}s (classified as {t.department_code})")
    except Exception as error:
        report(False, "AI model", f"{type(error).__name__}: {str(error)[:200]}")


def main() -> int:
    print("PartsDesk setup check\n")

    # 1. .env file and settings
    if not ENV_FILE.exists():
        report(False, ".env file", f"not found. Copy .env.example to .env in {ENV_FILE.parent}")
        return 1
    try:
        from app.config import get_settings
        s = get_settings()
    except Exception as error:
        report(False, "Settings", f"{error}\n         Fill in the empty values in .env")
        return 1
    weak = [n for n, v in (("DB_PASSWORD", s.db_password), ("APP_DB_PASSWORD", s.app_db_password),
                           ("REDIS_PASSWORD", s.redis_password))
            if len(v.get_secret_value()) < 12]
    if len(s.jwt_secret.get_secret_value()) < 32:
        weak.append("JWT_SECRET (at least 32 characters)")
    report(not weak, "Settings", "loaded" if not weak else f"use a longer random value for {', '.join(weak)}")

    # 2. PostgreSQL + extensions
    try:
        import psycopg
        with psycopg.connect(s.db_owner_conninfo) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
            exts = {r[0]: r[1] for r in conn.execute("SELECT extname, extversion FROM pg_extension")}
        report(True, "PostgreSQL", f"version {version} on {s.db_host}:{s.db_port}")
        for ext in ("vector", "citext", "pgcrypto"):
            report(ext in exts, f"Extension {ext}", exts.get(ext, "missing (see db/init/001_extensions.sql)"))
        check_database(s)
    except Exception as error:
        text = str(error)
        if "password authentication failed" in text:
            hint = ("The database was created with a different password than the one in .env."
                    "\n         Reset it (deletes all data): docker compose down -v, then docker compose up -d")
        else:
            hint = "Is Docker running? Try (in the PartsDesk folder): docker compose up -d"
        report(False, "PostgreSQL", f"{type(error).__name__}: {text}".strip() + f"\n         {hint}")

    # 3. Redis
    try:
        from app.cache import get_redis
        r = get_redis()
        r.ping()
        report(True, "Redis", f"version {r.info('server')['redis_version']} on {s.redis_host}:{s.redis_port}")
    except Exception as error:
        name = type(error).__name__
        if name == "AuthenticationError":
            hint = ("Redis was started with a different password than the one in .env."
                    "\n         Reset it: docker compose down -v, then docker compose up -d")
        else:
            hint = "Is Docker running? Try (in the PartsDesk folder): docker compose up -d"
        report(False, "Redis", f"{name}: {error}\n         {hint}")

    # 4. E-mail (Mailpit in development)
    try:
        msg = EmailMessage()
        msg["From"] = s.smtp_from
        msg["To"] = "setup-check@tekmotif.test"
        msg["Subject"] = "PartsDesk setup check"
        msg.set_content("If you can read this in Mailpit, e-mail sending works.")
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=5) as smtp:
            if s.smtp_use_tls:
                smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password.get_secret_value())
            smtp.send_message(msg)
        where = "open http://localhost:8025 to see it" if s.smtp_port == 1025 else f"sent via {s.smtp_host}"
        report(True, "E-mail", f"test message sent, {where}")
    except Exception as error:
        report(False, "E-mail", f"{type(error).__name__}: {error}")

    # 5. The ERP connection (Step 2, chosen in the web app since Step 9): read-only login
    check_erp(s)

    # 6. Embeddings (Step 5) and the chat model (Step 6): one tiny request each
    check_embeddings(s)
    check_model(s)

    # 7. Background worker (Step 8): is one running? A warning, not a failure: it may simply not be started yet.
    if s.jobs_mode.lower() == "inline":
        print("  [SKIP] Worker: JOBS_MODE=inline, the API does the background work itself")
    else:
        try:
            import redis as _redis
            r = _redis.Redis(host=s.redis_host, port=s.redis_port, password=s.redis_password.get_secret_value(),
                             socket_timeout=2, decode_responses=True)
            name = r.get("pd:worker:heartbeat")
            if name:
                report(True, "Worker", f"running ({name})")
            else:
                print("  [WARN] Worker: none running. New tickets wait until you start one:\n"
                      "         python scripts/worker.py   (in its own terminal, from the backend folder)")
        except Exception as error:
            print(f"  [WARN] Worker: could not ask Redis ({type(error).__name__})")

    passed = sum(results)
    print(f"\n{passed} of {len(results)} checks passed.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
