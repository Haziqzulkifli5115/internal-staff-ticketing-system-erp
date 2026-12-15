"""Shared test setup.

The database tests log in as the backend's own login (partsdesk_app), so row-level security applies
exactly as it will in the real system. Everything they create happens inside one transaction that is
rolled back at the end, so the database is left exactly as it was.
"""

import os
from uuid import uuid4

# Tests never call OpenAI or ERPNext: offline, free, repeatable (see app/ai and app/erp)
os.environ["EMBED_PROVIDER"] = "fake"
os.environ["LLM_PROVIDER"] = "fake"        # keyword rules instead of a paid model (app/ai/llm.py)
os.environ["ERP_PROVIDER"] = "fake"        # mock data file instead of a real ERP (app/erp/registry.py)
os.environ["JOBS_MODE"] = "inline"         # the API does the AI work itself, so tests need no worker (app/jobs.py)

import psycopg  # noqa: E402
import pytest  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.config import get_settings  # noqa: E402

# key: (role, department code)
PEOPLE = {
    "staff_prc": ("staff", "PRC"),
    "staff_fin": ("staff", "FIN"),
    "eng": ("engineer", "ENG"),
    "rep_prc": ("dept_rep", "PRC"),
    "head_prc": ("dept_head", "PRC"),
    "head_fin": ("dept_head", "FIN"),
    "mgmt": ("management", "MGT"),
    "admin": ("admin", "IT"),
}


class World:
    """A small test company inside the real database, plus helpers to act as each person."""

    def __init__(self, conn: psycopg.Connection):
        self.conn = conn
        self.tag = uuid4().hex[:8]
        self.users: dict[str, str] = {}
        self.docs: dict[str, str] = {}
        self.tickets: dict[str, str] = {}
        self.departments = {r["code"]: r["id"] for r in conn.execute("SELECT code, id FROM departments")}

    # -- acting as someone
    def as_system(self) -> None:
        self.conn.execute("SELECT set_config('app.user_id', '', true), set_config('app.role', 'system', true)")

    def as_user(self, key: str | None) -> None:
        self.conn.execute("SELECT set_config('app.user_id', %s::text, true), set_config('app.role', '', true)",
                          (str(self.users[key]) if key else "",))

    def q(self, query: str, params=()) -> list[dict]:
        cur = self.conn.execute(query, params)
        return cur.fetchall() if cur.description else []

    # -- what the current person can see, limited to the test company's rows
    def visible_docs(self) -> set[str]:
        ids = list(self.docs.values())
        rows = self.q("SELECT id FROM documents WHERE id = ANY(%s)", (ids,))
        names = {v: k for k, v in self.docs.items()}
        return {names[r["id"]] for r in rows}

    def visible_tickets(self) -> set[str]:
        rows = self.q("SELECT id FROM tickets WHERE id = ANY(%s)", (list(self.tickets.values()),))
        names = {v: k for k, v in self.tickets.items()}
        return {names[r["id"]] for r in rows}

    def visible_messages(self) -> set[str]:
        rows = self.q("SELECT body FROM ticket_messages WHERE ticket_id = ANY(%s)", (list(self.tickets.values()),))
        return {r["body"] for r in rows}

    # -- building the test company
    def build(self) -> None:
        self.as_system()
        for key, (role, dept) in PEOPLE.items():
            row = self.q(
                "INSERT INTO users (email, full_name, role, department_id) VALUES (%s, %s, %s, %s) RETURNING id",
                (f"{key}.{self.tag}@example.test", f"Test {key}", role, self.departments[dept]))[0]
            self.users[key] = row["id"]

        def doc(name, dept, sensitivity, technical=False, status="approved", uploaded_by=None):
            approved = status == "approved"
            row = self.q(
                """INSERT INTO documents (title, department_id, sensitivity, is_technical, status,
                                          uploaded_by, approved_by, approved_at, processing_state)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN now() END, 'ready') RETURNING id""",
                (f"{name} {self.tag}", self.departments[dept], sensitivity, technical, status,
                 self.users.get(uploaded_by), self.users["head_prc"] if approved else None, approved))[0]
            self.docs[name] = row["id"]

        doc("general", "PRC", "general", uploaded_by="rep_prc")
        doc("prc_dept", "PRC", "department", uploaded_by="rep_prc")
        doc("qua_tech", "QUA", "department", technical=True)
        doc("prc_conf", "PRC", "confidential", uploaded_by="head_prc")
        doc("hr_restricted", "HR", "restricted")
        doc("prc_pending", "PRC", "department", status="pending_approval", uploaded_by="rep_prc")

        self.q("INSERT INTO document_allowed_users (document_id, user_id) VALUES (%s, %s)",
               (self.docs["hr_restricted"], self.users["staff_fin"]))
        self.q("INSERT INTO document_chunks (document_id, chunk_index, content) VALUES (%s, 0, 'cost sheet')",
               (self.docs["prc_conf"],))

        def ticket(name, requester, dept, assigned=None):
            row = self.q(
                """INSERT INTO tickets (requester_id, department_id, subject, question, assigned_to)
                   VALUES (%s, %s, %s, 'Test question for the access rules', %s) RETURNING id""",
                (self.users[requester], self.departments[dept], f"{name} {self.tag}", self.users.get(assigned)))[0]
            self.tickets[name] = row["id"]

        ticket("tk_fin", "staff_prc", "FIN")                     # staff asks Finance
        ticket("tk_prc", "eng", "PRC", assigned="rep_prc")       # engineer asks Procurement
        self.q("INSERT INTO ticket_messages (ticket_id, author_type, body) VALUES (%s, 'ai', 'answer')",
               (self.tickets["tk_fin"],))
        self.q("""INSERT INTO ticket_messages (ticket_id, author_type, body, is_internal)
                  VALUES (%s, 'system', 'internal note', true)""", (self.tickets["tk_fin"],))
        self.as_user(None)


@pytest.fixture(scope="module")
def world():
    settings = get_settings()
    try:
        conn = psycopg.connect(settings.db_conninfo, row_factory=dict_row)
    except psycopg.OperationalError as error:
        pytest.skip(f"Database not reachable as {settings.app_db_user} (run python scripts/migrate.py): {error}")
    try:
        with conn.transaction(force_rollback=True):
            w = World(conn)
            w.build()
            yield w
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def isolated(request):
    """Each test runs in its own savepoint, so one failing test cannot break the ones after it."""
    if "world" not in request.fixturenames:
        yield
        return
    w = request.getfixturevalue("world")
    with w.conn.transaction(force_rollback=True):
        yield
