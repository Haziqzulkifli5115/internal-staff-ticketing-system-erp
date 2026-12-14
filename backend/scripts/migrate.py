"""Create or update the PartsDesk database tables.

Runs every file in db/migrations that has not run yet, in order (001, 002, ...), each in its own
transaction, and remembers it in the schema_migrations table. Then it makes sure the backend's own
login (APP_DB_USER) exists with only the rights it needs.

Run from the backend folder with the virtual environment active:
    python scripts/migrate.py           apply what is new
    python scripts/migrate.py --status  only show what has and has not run

Never edit a migration that has already run; add a new numbered file instead.
"""

import hashlib
import sys
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import ROOT, get_settings  # noqa: E402

MIGRATIONS_DIR = ROOT / "db" / "migrations"


def checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ensure_app_login(conn: psycopg.Connection, user: str, password: str) -> None:
    """The backend logs in as a normal user: not superuser, cannot skip row-level security."""
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (user,)).fetchone()
    verb = "ALTER" if exists else "CREATE"
    conn.execute(sql.SQL(
        verb + " ROLE {} WITH LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
    ).format(sql.Identifier(user), sql.Literal(password)))
    print(f"  login {user} {'updated' if exists else 'created'}")


def grant_app_rights(conn: psycopg.Connection, user: str, database: str) -> None:
    app = sql.Identifier(user)
    for statement in (
        "GRANT CONNECT ON DATABASE {db} TO {app}",
        "GRANT USAGE ON SCHEMA public TO {app}",
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {app}",
        "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {app}",
        # Belt and braces on top of the policies and triggers:
        "REVOKE ALL ON schema_migrations FROM {app}",
        "REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM {app}",
    ):
        conn.execute(sql.SQL(statement).format(app=app, db=sql.Identifier(database)))
    print(f"  rights for {user}: read/write data, no table changes, audit log add-only")


def main() -> int:
    status_only = "--status" in sys.argv
    s = get_settings()
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not files:
        print(f"No migration files in {MIGRATIONS_DIR}")
        return 1

    try:
        conn = psycopg.connect(s.db_owner_conninfo, autocommit=True)
    except psycopg.OperationalError as error:
        print(f"Cannot connect to PostgreSQL as {s.db_user}: {error}\nIs Docker running? docker compose up -d")
        return 1

    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename   text PRIMARY KEY,
                checksum   text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now())""")
        applied = dict(conn.execute("SELECT filename, checksum FROM schema_migrations").fetchall())

        print("Migrations")
        changed, todo = [], []
        for path in files:
            text = path.read_text(encoding="utf-8")
            if path.name in applied:
                note = ""
                if applied[path.name] != checksum(text):
                    changed.append(path.name)
                    note = "  (WARNING: file changed after it was applied)"
                print(f"  [done]    {path.name}{note}")
            else:
                todo.append((path, text))
                print(f"  [pending] {path.name}")

        if status_only:
            return 0

        for path, text in todo:
            print(f"Applying {path.name} ...")
            try:
                with conn.transaction():
                    conn.execute(text)
                    conn.execute("INSERT INTO schema_migrations (filename, checksum) VALUES (%s, %s)",
                                 (path.name, checksum(text)))
            except psycopg.Error as error:
                print(f"\n{path.name} failed and was rolled back; nothing from it was kept.\n{error}")
                return 1

        print("App login")
        ensure_app_login(conn, s.app_db_user, s.app_db_password.get_secret_value())
        grant_app_rights(conn, s.app_db_user, s.db_name)

    if changed:
        print(f"\nWARNING: {', '.join(changed)} changed after being applied. Changes in an applied file are "
              "NOT run. Put changes in a new numbered file instead, or reset: docker compose down -v")
    print(f"\nDone: {len(todo)} applied, {len(files) - len(todo)} already there.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
