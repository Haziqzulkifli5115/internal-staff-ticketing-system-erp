import re
from uuid import uuid4

import jwt
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.cache import get_redis
from app.config import get_settings
from app.main import app
from app.security.email_rules import EmailRejected, check_signup_email
from app.security.passwords import hash_password, password_problems

GOOD_PASSWORD = "Brake-Caliper-Torque-88"
TEST_EMAIL_PATTERN = "pdtest-%@tekmotif.test"


def owner():
    return psycopg.connect(get_settings().db_owner_conninfo, row_factory=dict_row, autocommit=True)


def clean_up():
    with owner() as conn:
        conn.execute("DELETE FROM email_outbox WHERE to_address LIKE %s", (TEST_EMAIL_PATTERN,))
        conn.execute("DELETE FROM email_outbox WHERE kind = 'account_review' AND body_text LIKE %s", ("%pdtest-%",))
        conn.execute("DELETE FROM users WHERE email LIKE %s", (TEST_EMAIL_PATTERN,))


def new_email() -> str:
    return f"pdtest-{uuid4().hex[:10]}@tekmotif.test"


def token_from_last_email(email: str, kind: str) -> str:
    with owner() as conn:
        row = conn.execute("""SELECT body_text FROM email_outbox WHERE to_address = %s AND kind = %s
                              ORDER BY created_at DESC LIMIT 1""", (email, kind)).fetchone()
    assert row, f"no {kind} e-mail for {email}"
    return re.search(r"token=([A-Za-z0-9_-]+)", row["body_text"]).group(1)


def make_user(role="staff", dept="ENG", verified=True, password=GOOD_PASSWORD) -> str:
    email = new_email()
    with owner() as conn:
        conn.execute(
            """INSERT INTO users (email, full_name, password_hash, role, department_id, email_verified_at)
               VALUES (%s, 'Test Person', %s, %s, (SELECT id FROM departments WHERE code = %s),
                       CASE WHEN %s THEN now() END)""", (email, hash_password(password), role, dept, verified))
    return email


def login(client, email, password=GOOD_PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def it_reviewer(client):
    return auth(login(client, make_user("dept_rep", "IT")).json()["access_token"])


def pending_request(client, reviewer, email, kind):
    rows = client.get("/account-requests", headers=reviewer).json()
    return next(r for r in rows if r["email"] == email and r["kind"] == kind)


def emails_to(email: str, kind: str) -> int:
    with owner() as conn:
        return conn.execute("SELECT count(*) AS n FROM email_outbox WHERE to_address = %s AND kind = %s",
                            (email, kind)).fetchone()["n"]


def add_person(client, reviewer, email, name="Aisyah Rahman", dept="ENG", role="staff"):
    return client.post("/people", headers=reviewer,
                       json={"email": email, "full_name": name, "department_code": dept, "role": role})


def invite_token(email: str) -> str:
    with owner() as conn:
        row = conn.execute("""SELECT body_text FROM email_outbox WHERE to_address = %s AND kind = 'account_review'
                              AND subject = 'Your PartsDesk account is ready' ORDER BY created_at DESC LIMIT 1""",
                           (email,)).fetchone()
    assert row, f"no invitation for {email}"
    return re.search(r"token=([A-Za-z0-9_-]+)", row["body_text"]).group(1)


@pytest.fixture(scope="module")
def client():
    clean_up()
    with TestClient(app) as c:
        yield c
    clean_up()


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    r = get_redis()
    for key in r.scan_iter("rl:*"):
        r.delete(key)


def test_self_signup_is_gone(client):
    resp = client.post("/auth/register", json={"email": new_email(), "full_name": "Someone", "password": GOOD_PASSWORD,
                                               "department_code": "ENG"})
    assert resp.status_code in (404, 405)


def test_it_adds_a_person_who_chooses_their_own_password(client):
    email = new_email()
    resp = add_person(client, it_reviewer(client), email, dept="PRD", role="dept_rep")
    assert resp.status_code == 201 and resp.json()["role"] == "dept_rep"
    assert login(client, email).status_code == 401
    token = invite_token(email)
    assert client.post("/auth/reset-password", json={"token": token, "new_password": GOOD_PASSWORD}).status_code == 200
    assert emails_to(email, "reset_password") == 0
    resp = login(client, email)
    assert resp.status_code == 200
    me = client.get("/auth/me", headers=auth(resp.json()["access_token"])).json()
    assert me["email"] == email and me["role"] == "dept_rep" and me["department_code"] == "PRD"


def test_invite_link_works_once(client):
    email = new_email()
    add_person(client, it_reviewer(client), email)
    token = invite_token(email)
    assert client.post("/auth/reset-password", json={"token": token, "new_password": GOOD_PASSWORD}).status_code == 200
    assert client.post("/auth/reset-password",
                       json={"token": token, "new_password": "Another-Good-Pass-77"}).status_code == 400


def test_expired_invite_link_refused(client):
    email = new_email()
    add_person(client, it_reviewer(client), email)
    token = invite_token(email)
    with owner() as conn:
        conn.execute("""UPDATE auth_tokens SET expires_at = now() - interval '1 minute'
                        WHERE user_id = (SELECT id FROM users WHERE email = %s)""", (email,))
    assert client.post("/auth/reset-password", json={"token": token, "new_password": GOOD_PASSWORD}).status_code == 400


def test_only_it_and_admin_add_people_and_only_admin_adds_admins(client):
    staff = auth(login(client, make_user("staff", "IT")).json()["access_token"])
    assert add_person(client, staff, new_email()).status_code == 403
    rep_prd = auth(login(client, make_user("dept_rep", "PRD")).json()["access_token"])
    assert add_person(client, rep_prd, new_email()).status_code == 403
    assert add_person(client, it_reviewer(client), new_email(), role="admin").status_code == 403
    admin = auth(login(client, make_user("admin", "IT")).json()["access_token"])
    assert add_person(client, admin, new_email(), role="admin").status_code == 201


def test_adding_an_existing_email_is_refused(client):
    email = make_user()
    assert add_person(client, it_reviewer(client), email).status_code == 409


@pytest.mark.parametrize("address", [
    "someone@gmail.com",
    "not-an-email",
    "two@@tekmotif.test",
    "space in@tekmotif.test",
    "a" * 250 + "@tekmotif.test",
    "x@tekmotif.test.evil.com",
])
def test_adding_people_refuses_bad_emails(client, address):
    assert add_person(client, it_reviewer(client), address).status_code == 422


def test_disposable_domains_refused_even_when_any_domain_is_allowed():
    with pytest.raises(EmailRejected, match="Throwaway"):
        check_signup_email("someone@mailinator.com", allowed_domains=set())
    assert check_signup_email("Someone@Example.com", allowed_domains=set()) == "someone@example.com"


@pytest.mark.parametrize("password, reason", [
    ("short1!", "at least 12"),
    ("password1234", "too common"),
    ("aaaaaaaaaaaaaaa", "different characters"),
    ("Aisyah-is-great-2026", "your name"),
    (" Leading-space-pass1", "space"),
])
def test_weak_passwords_refused(client, password, reason):
    email = new_email()
    add_person(client, it_reviewer(client), email, name="Aisyah Rahman")
    resp = client.post("/auth/reset-password", json={"token": invite_token(email), "new_password": password})
    assert resp.status_code == 422 and reason in resp.json()["detail"]


def test_password_rules_accept_a_good_password():
    assert password_problems(GOOD_PASSWORD, "aisyah@tekmotif.test", "Aisyah Rahman") == []


def test_wrong_password_and_unknown_email_look_the_same(client):
    email = make_user()
    wrong = login(client, email, "Wrong-Password-1234")
    unknown = login(client, new_email(), "Wrong-Password-1234")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_account_locks_after_five_wrong_passwords(client):
    email = make_user()
    for _ in range(5):
        assert login(client, email, "Wrong-Password-1234").status_code == 401
    assert login(client, email).status_code == 401
    with owner() as conn:
        user_id = conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()["id"]
        actions = {r["action"] for r in conn.execute(
            "SELECT action FROM audit_log WHERE target_id = %s", (str(user_id),))}
    assert "auth.account_locked" in actions


def test_rate_limit_stops_rapid_guessing(client):
    email = make_user()
    codes = [login(client, email, f"Wrong-Password-{i:04d}").status_code for i in range(12)]
    assert 429 in codes


@pytest.mark.parametrize("payload", [
    {"email": "' OR '1'='1", "password": "' OR '1'='1"},
    {"email": "admin@tekmotif.test'; DROP TABLE users; --", "password": "x"},
    {"email": "x@tekmotif.test", "password": "x' UNION SELECT password_hash FROM users --"},
])
def test_sql_injection_attempts_fail_safely(client, payload):
    resp = client.post("/auth/login", json=payload)
    assert resp.status_code == 401
    with owner() as conn:
        assert conn.execute("SELECT to_regclass('public.users') IS NOT NULL AS ok").fetchone()["ok"]


@pytest.mark.parametrize("body", [
    '{"email": "x@tekmotif.test"',
    '{"email": ["a"], "password": {"$gt": ""}}',
    '{"email": "x@tekmotif.test", "password": "' + "A" * 5000 + '"}',
    '{"email": "x@tekmotif.test", "password": "pw", "is_admin": true}',
])
def test_malformed_input_is_refused_without_echo(client, body):
    resp = client.post("/auth/login", content=body, headers={"Content-Type": "application/json"})
    assert resp.status_code == 422
    assert "AAAA" not in resp.text and "$gt" not in resp.text


def test_refresh_gives_new_token_and_old_refresh_token_cannot_be_reused(client):
    email = make_user()
    client.cookies.clear()
    first = login(client, email)
    stolen = client.cookies.get("pd_refresh")
    again = client.post("/auth/refresh")
    assert again.status_code == 200
    with owner() as conn:
        conn.execute("""UPDATE user_sessions SET revoked_at = now() - interval '1 minute'
                        WHERE user_id = (SELECT id FROM users WHERE email = %s) AND revoked_at IS NOT NULL""", (email,))
    client.cookies.clear()
    client.cookies.set("pd_refresh", stolen)
    assert client.post("/auth/refresh").status_code == 401
    assert client.get("/auth/me", headers=auth(again.json()["access_token"])).status_code == 401
    assert client.get("/auth/me", headers=auth(first.json()["access_token"])).status_code == 401


def test_two_tabs_refreshing_at_once_is_not_treated_as_theft(client):
    email = make_user()
    client.cookies.clear()
    login(client, email)
    first_cookie = client.cookies.get("pd_refresh")
    winner = client.post("/auth/refresh")
    assert winner.status_code == 200
    client.cookies.clear()
    client.cookies.set("pd_refresh", first_cookie)
    assert client.post("/auth/refresh").status_code == 401
    assert client.get("/auth/me", headers=auth(winner.json()["access_token"])).status_code == 200


def test_logout_ends_the_session_immediately(client):
    token = login(client, make_user()).json()["access_token"]
    assert client.post("/auth/logout", headers=auth(token)).status_code == 200
    assert client.get("/auth/me", headers=auth(token)).status_code == 401


def test_forged_tokens_are_refused(client):
    token = login(client, make_user()).json()["access_token"]
    claims = jwt.decode(token, options={"verify_signature": False})
    forged = jwt.encode(claims, "a-guessed-secret-that-is-long-enough-32b", algorithm="HS256")
    unsigned = jwt.encode(claims, key=None, algorithm="none")
    for bad in (forged, unsigned, token[:-4] + "abcd", "not.a.token"):
        assert client.get("/auth/me", headers=auth(bad)).status_code == 401
    assert client.get("/auth/me").status_code == 401


def test_password_reset_flow(client):
    email = make_user()
    old_session = login(client, email).json()["access_token"]
    assert client.post("/auth/forgot-password", json={"email": email}).status_code == 202
    assert emails_to(email, "reset_password") == 0
    reviewer = it_reviewer(client)
    request = pending_request(client, reviewer, email, "password_reset")
    assert client.post(f"/account-requests/{request['id']}/approve", headers=reviewer).status_code == 200
    token = token_from_last_email(email, "reset_password")
    new_password = "Gearbox-Housing-Cover-410"
    assert client.post("/auth/reset-password", json={"token": token, "new_password": new_password}).status_code == 200
    assert client.get("/auth/me", headers=auth(old_session)).status_code == 401
    assert login(client, email).status_code == 401
    assert login(client, email, new_password).status_code == 200
    assert client.post("/auth/reset-password",
                       json={"token": token, "new_password": "Another-Good-Pass-77"}).status_code == 400


def test_forgot_password_for_unknown_email_looks_the_same(client):
    known = client.post("/auth/forgot-password", json={"email": make_user()})
    unknown = client.post("/auth/forgot-password", json={"email": new_email()})
    assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json()


def test_only_admin_can_manage_users(client):
    staff = login(client, make_user("staff")).json()["access_token"]
    assert client.get("/admin/users", headers=auth(staff)).status_code == 403


def test_admin_changes_role_and_it_applies_at_once(client):
    admin = login(client, make_user("admin", "IT")).json()["access_token"]
    person_email = make_user("staff", "PRC")
    person = login(client, person_email).json()["access_token"]
    target = client.get("/admin/users", params={"search": person_email}, headers=auth(admin)).json()["users"][0]
    resp = client.patch(f"/admin/users/{target['id']}", json={"role": "dept_rep"}, headers=auth(admin))
    assert resp.status_code == 200 and resp.json()["role"] == "dept_rep"
    assert client.get("/auth/me", headers=auth(person)).json()["role"] == "dept_rep"
    client.post(f"/admin/users/{target['id']}/deactivate", json={"password": GOOD_PASSWORD}, headers=auth(admin))
    assert client.get("/auth/me", headers=auth(person)).status_code == 401


def test_admin_cannot_remove_own_admin_role(client):
    email = make_user("admin", "IT")
    token = login(client, email).json()["access_token"]
    me = client.get("/auth/me", headers=auth(token)).json()
    assert client.patch(f"/admin/users/{me['id']}", json={"role": "staff"}, headers=auth(token)).status_code == 400


def test_admin_user_list_is_paged(client):
    admin = auth(login(client, make_user("admin", "IT")).json()["access_token"])
    for _ in range(3):
        make_user("staff", "PRC")
    first = client.get("/admin/users", params={"search": "pdtest-", "limit": 2}, headers=admin).json()
    second = client.get("/admin/users", params={"search": "pdtest-", "limit": 2, "offset": 2}, headers=admin).json()
    assert first["total"] >= 4 and first["limit"] == 2 and len(first["users"]) == 2
    assert {u["id"] for u in first["users"]}.isdisjoint(u["id"] for u in second["users"])
    assert client.get("/admin/users", params={"limit": 500}, headers=admin).status_code == 422


def test_deactivating_needs_the_admins_password(client):
    admin = auth(login(client, make_user("admin", "IT")).json()["access_token"])
    person_email = make_user("staff", "PRC")
    person = login(client, person_email).json()["access_token"]
    target = client.get("/admin/users", params={"search": person_email}, headers=admin).json()["users"][0]

    assert client.patch(f"/admin/users/{target['id']}", json={"is_active": False}, headers=admin).status_code == 400
    wrong = client.post(f"/admin/users/{target['id']}/deactivate", json={"password": "not-my-password"}, headers=admin)
    assert wrong.status_code == 403
    assert client.get("/auth/me", headers=auth(person)).status_code == 200

    right = client.post(f"/admin/users/{target['id']}/deactivate", json={"password": GOOD_PASSWORD}, headers=admin)
    assert right.status_code == 200 and right.json()["is_active"] is False
    assert client.get("/auth/me", headers=auth(person)).status_code == 401
    with owner() as conn:
        actions = [r["action"] for r in conn.execute(
            "SELECT action FROM audit_log WHERE target_id = %s ORDER BY occurred_at", (target["id"],))]
    assert "admin.password_check_failed" in actions and "admin.user_changed" in actions

    back = client.patch(f"/admin/users/{target['id']}", json={"is_active": True}, headers=admin)
    assert back.status_code == 200 and back.json()["is_active"] is True


def test_too_many_wrong_admin_passwords_are_stopped(client):
    admin = auth(login(client, make_user("admin", "IT")).json()["access_token"])
    target = client.get("/admin/users", params={"search": make_user("staff", "PRC")}, headers=admin).json()["users"][0]
    url = f"/admin/users/{target['id']}/deactivate"
    codes = [client.post(url, json={"password": f"guess-{i}"}, headers=admin).status_code for i in range(6)]
    assert codes[:5] == [403] * 5 and codes[5] == 429
    assert client.post(url, json={"password": GOOD_PASSWORD}, headers=admin).status_code == 429


def test_admin_cannot_deactivate_themselves(client):
    email = make_user("admin", "IT")
    token = auth(login(client, email).json()["access_token"])
    me = client.get("/auth/me", headers=token).json()
    resp = client.post(f"/admin/users/{me['id']}/deactivate", json={"password": GOOD_PASSWORD}, headers=token)
    assert resp.status_code == 400


def test_only_it_reps_heads_and_admin_review_accounts(client):
    for role, dept in (("staff", "IT"), ("dept_rep", "PRD"), ("dept_head", "FIN"), ("management", "MGT")):
        headers = auth(login(client, make_user(role, dept)).json()["access_token"])
        assert client.get("/account-requests", headers=headers).status_code == 403
    for role, dept in (("dept_rep", "IT"), ("dept_head", "IT"), ("admin", "IT")):
        headers = auth(login(client, make_user(role, dept)).json()["access_token"])
        assert client.get("/account-requests", headers=headers).status_code == 200


def test_declined_reset_keeps_the_old_password(client):
    email = make_user()
    client.post("/auth/forgot-password", json={"email": email})
    client.post("/auth/forgot-password", json={"email": email})
    reviewer = it_reviewer(client)
    rows = [r for r in client.get("/account-requests", headers=reviewer).json() if r["email"] == email]
    assert len(rows) == 1
    client.post(f"/account-requests/{rows[0]['id']}/reject", headers=reviewer, json={"reason": "Not requested by the owner"})
    assert emails_to(email, "reset_password") == 0
    assert login(client, email).status_code == 200


def test_reviewers_cannot_approve_their_own_request(client):
    email = make_user("dept_rep", "IT")
    me = auth(login(client, email).json()["access_token"])
    client.post("/auth/forgot-password", json={"email": email})
    request = pending_request(client, me, email, "password_reset")
    assert client.post(f"/account-requests/{request['id']}/approve", headers=me).status_code == 403

