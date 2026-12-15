"""Step 8: the background worker, the daily AI limits and the production settings check.

The worker functions are called with only=<id>, so the tests never touch tickets or documents of yours
that happen to be waiting in the same database.

Run from the backend folder:  python -m pytest -v tests/test_worker.py
"""

import hashlib
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import jobs
from app.config import Settings, get_settings
from app.documents import service as documents
from app.main import app
from tests.test_accounts import GOOD_PASSWORD, auth, login, make_user, owner


def clean_up():
    with owner() as conn:
        tickets = [r["id"] for r in conn.execute(
            "SELECT id FROM tickets WHERE requester_id IN (SELECT id FROM users WHERE email LIKE 'pdtest-%%')")]
        docs = [r["id"] for r in conn.execute("SELECT id FROM documents WHERE title LIKE 'pdworker%%'")]
        conn.execute("DELETE FROM work_claims WHERE target_id = ANY(%s)", (tickets + docs,))
        conn.execute("DELETE FROM tickets WHERE id = ANY(%s)", (tickets,))
        conn.execute("DELETE FROM documents WHERE id = ANY(%s)", (docs,))
        conn.execute("DELETE FROM email_outbox WHERE to_address LIKE 'pdtest-%%'")
        conn.execute("DELETE FROM users WHERE email LIKE 'pdtest-%%'")
    for doc_id in docs:
        documents.stored_file(doc_id).unlink(missing_ok=True)


@pytest.fixture(scope="module")
def client():
    clean_up()
    with TestClient(app) as c:
        yield c
    clean_up()


@pytest.fixture
def requester():
    return make_user("staff", "PRD")


def waiting_ticket(email: str, question="How many RM-FST-M10B do we have in stock, available now?") -> str:
    """A ticket saved the way the API saves it in worker mode: status 'new', nobody working on it yet."""
    with owner() as conn:
        ticket_id = conn.execute(
            """INSERT INTO tickets (requester_id, subject, question)
               VALUES ((SELECT id FROM users WHERE email = %s), 'Worker test', %s) RETURNING id""",
            (email, question)).fetchone()["id"]
        conn.execute("INSERT INTO ticket_events (ticket_id, event_type, data) VALUES (%s, 'created', '{}')", (ticket_id,))
    return ticket_id


def ticket(ticket_id) -> dict:
    with owner() as conn:
        return conn.execute("SELECT status::text AS status FROM tickets WHERE id = %s", (ticket_id,)).fetchone()


def claim_row(ticket_id):
    with owner() as conn:
        return conn.execute("SELECT attempts FROM work_claims WHERE target_id = %s", (ticket_id,)).fetchone()


# ---------------------------------------------------------------- the worker

def test_worker_runs_the_ai_on_a_waiting_ticket(client, requester):
    ticket_id = waiting_ticket(requester)
    assert jobs.run_ticket("pytest", only=ticket_id) is True
    assert ticket(ticket_id)["status"] == "ai_answered"
    assert claim_row(ticket_id) is None                       # finished work leaves no claim behind
    assert jobs.run_ticket("pytest", only=ticket_id) is False  # nothing left to do


def test_two_workers_never_take_the_same_ticket(client, requester):
    ticket_id = waiting_ticket(requester)
    assert jobs.claim("ticket", "worker-1", only=ticket_id) == (ticket_id, 1)
    assert jobs.claim("ticket", "worker-2", only=ticket_id) is None
    assert ticket(ticket_id)["status"] == "new"


def test_a_crashed_workers_ticket_is_taken_again_after_the_lease(client, requester):
    ticket_id = waiting_ticket(requester)
    jobs.claim("ticket", "worker-that-crashed", only=ticket_id)
    with owner() as conn:
        conn.execute("UPDATE work_claims SET claimed_at = now() - interval '1 hour' WHERE target_id = %s", (ticket_id,))
    assert jobs.claim("ticket", "worker-2", only=ticket_id) == (ticket_id, 2)


def test_a_ticket_that_keeps_failing_goes_to_people(client, requester):
    ticket_id = waiting_ticket(requester)
    with owner() as conn:
        conn.execute("""INSERT INTO work_claims (kind, target_id, attempts, claimed_at)
                        VALUES ('ticket', %s, %s, now() - interval '1 hour')""", (ticket_id, jobs.MAX_ATTEMPTS))
    assert jobs.run_ticket("pytest", only=ticket_id) is True
    assert ticket(ticket_id)["status"] == "escalated"


def test_worker_reads_a_waiting_document(client, requester):
    data = b"Torque table. M10 bolts on the press line are tightened to 45 Nm."
    doc_id = uuid4()
    get_settings().upload_path.mkdir(parents=True, exist_ok=True)
    documents.stored_file(doc_id).write_bytes(data)
    with owner() as conn:
        conn.execute("""INSERT INTO documents (id, department_id, title, sensitivity, status, file_name, sha256)
                        VALUES (%s, (SELECT id FROM departments WHERE code = 'PRD'), %s, 'department',
                                'pending_approval', 'torque.txt', %s)""",
                     (doc_id, f"pdworker torque {uuid4().hex[:6]}", hashlib.sha256(data).hexdigest()))
    assert jobs.run_document("pytest", only=doc_id) is True
    with owner() as conn:
        doc = conn.execute("SELECT processing_state, chunk_count FROM documents WHERE id = %s", (doc_id,)).fetchone()
    assert doc["processing_state"] == "ready" and doc["chunk_count"] >= 1


def test_inline_mode_leaves_nothing_for_a_worker(client, requester):
    """Tests run JOBS_MODE=inline: the API reserves and finishes the ticket itself."""
    h = auth(login(client, requester, GOOD_PASSWORD).json()["access_token"])
    resp = client.post("/tickets", headers=h, json={"subject": "Leave", "question": "How do I apply for annual leave?"})
    assert resp.status_code == 201
    ticket_id = resp.json()["id"]
    assert ticket(ticket_id)["status"] != "new"
    assert claim_row(ticket_id) is None


# ---------------------------------------------------------------- daily AI limits

def test_over_the_daily_ai_limit_the_ticket_goes_to_people(client, requester, monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_user_daily_limit", 0)
    h = auth(login(client, requester, GOOD_PASSWORD).json()["access_token"])
    resp = client.post("/tickets", headers=h, json={"subject": "Stock",
                                                    "question": "How many RM-FST-M10B do we have in stock, available now?"})
    t = client.get(f"/tickets/{resp.json()['id']}", headers=h).json()
    assert t["status"] == "escalated"
    assert any("limit" in m["body"] for m in t["messages"] if m["author_type"] == "ai")


# ---------------------------------------------------------------- production settings

def settings(**overrides) -> Settings:
    good = {"app_env": "production", "jwt_secret": "x" * 40, "db_password": "Qw8-long-random-db-pass",
            "app_db_password": "Zr4-long-random-app-pass", "redis_password": "Mn6-long-random-redis",
            "frontend_url": "https://partsdesk.example.com", "cookie_secure": True,
            "llm_provider": "openai", "embed_provider": "openai", "erp_provider": "erpnext",
            "erp_secret_key": "k" * 44}
    return Settings(_env_file=None, **{**good, **overrides})


def test_production_settings_that_are_safe_are_accepted():
    assert settings().is_production


@pytest.mark.parametrize("override, problem", [
    ({"jwt_secret": "short"}, "JWT_SECRET"),
    ({"db_password": "change-me-please"}, "DB_PASSWORD"),
    ({"frontend_url": "http://partsdesk.example.com"}, "FRONTEND_URL"),
    ({"cookie_secure": False}, "COOKIE_SECURE"),
    ({"llm_provider": "fake"}, "LLM_PROVIDER"),
])
def test_unsafe_production_settings_stop_the_api(override, problem):
    with pytest.raises(ValidationError, match=problem):
        settings(**override)


def test_development_does_not_need_production_settings():
    assert not settings(app_env="development", jwt_secret="short", cookie_secure=False).is_production
