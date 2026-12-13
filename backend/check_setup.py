"""Step 1 check: is everything set up and reachable?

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
    weak = [n for n, v in (("DB_PASSWORD", s.db_password), ("REDIS_PASSWORD", s.redis_password))
            if len(v.get_secret_value()) < 12]
    report(not weak, "Settings", "loaded" if not weak else f"use a longer random value for {', '.join(weak)}")

    # 2. PostgreSQL + extensions
    try:
        import psycopg
        with psycopg.connect(s.db_conninfo) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
            exts = {r[0]: r[1] for r in conn.execute("SELECT extname, extversion FROM pg_extension")}
        report(True, "PostgreSQL", f"version {version} on {s.db_host}:{s.db_port}")
        for ext in ("vector", "citext", "pgcrypto"):
            report(ext in exts, f"Extension {ext}", exts.get(ext, "missing (see db/init/001_extensions.sql)"))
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

    passed = sum(results)
    print(f"\n{passed} of {len(results)} checks passed.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
