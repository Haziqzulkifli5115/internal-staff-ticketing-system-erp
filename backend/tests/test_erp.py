"""Step 9: PartsDesk works with any ERP through adapters, or with no ERP at all.

* ERPNext's records are translated into the common format (app/erp/models.py)
* only lookups the connected ERP supports are run; with "No ERP" questions needing live data go to people
* the admin chooses the ERP and saves its login; the password is stored encrypted and never sent back

The admin tests save settings in your database, so they put back what was there afterwards.

Run from the backend folder:  python -m pytest -v tests/test_erp.py
"""

import json

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from pydantic import SecretStr

from app.ai.llm import ErpLookup
from app.config import get_settings
from app.erp import tools
from app.erp.base import ALL_TOOLS, NoErp, clean_code
from app.erp.erpnext import ERPNextAdapter, FakeERPNextAPI
from app.main import app
from app.security.secrets import decrypt
from tests.test_accounts import GOOD_PASSWORD, auth, login, make_user, owner
from tests.test_worker import clean_up


def lookup(tool, code=None, number=None):
    return ErpLookup(tool=tool, item_code=code, document_no=number)


# ---------------------------------------------------------------- the common format

class RawERPNext:
    """ERPNext's JSON as it really comes back, including a submitted order still labelled 'Draft'."""

    def purchase_order(self, number):
        return {"name": number, "supplier": "Fastenex (test)", "transaction_date": "2026-12-01",
                "schedule_date": "2026-12-20", "status": "Draft", "docstatus": 1, "per_received": 40,
                "items": [{"item_code": "RM-FST-M10B", "qty": 5000, "rate": 0.31, "received_qty": 2000}]}


def test_erpnext_records_become_the_common_format():
    po = ERPNextAdapter(RawERPNext()).purchase_order("PUR-ORD-2026-00009")
    assert po.number == "PUR-ORD-2026-00009" and po.supplier == "Fastenex (test)"
    assert po.due_on == "2026-12-20" and po.received_pct == 40
    assert po.status == "submitted (open)"            # ERPNext's own quirk is handled inside the adapter
    assert po.lines[0].item_code == "RM-FST-M10B" and po.lines[0].qty == 5000 and po.lines[0].rate == 0.31


def test_the_offline_erp_goes_through_the_same_translation():
    erp = ERPNextAdapter(FakeERPNextAPI())
    assert erp.capabilities == frozenset(ALL_TOOLS)
    bom = erp.bom("FG-BR-220")
    assert bom.item_code == "FG-BR-220" and bom.lines and bom.material_cost > 0
    assert erp.test_connection().ok


# ---------------------------------------------------------------- what the connected ERP can answer

def test_without_an_erp_nothing_is_looked_up(monkeypatch):
    monkeypatch.setattr(tools, "get_erp", NoErp)
    result = tools.run_lookups([lookup("stock", "RM-FST-M10B")], "staff", "PRD")
    assert result.facts == [] and result.not_connected == ["stock of RM-FST-M10B"]


class StockOnly(ERPNextAdapter):
    """An ERP that can only report stock, like a simple accounting package."""
    capabilities = frozenset({"stock"})


def test_only_lookups_the_erp_supports_are_run(monkeypatch):
    monkeypatch.setattr(tools, "get_erp", lambda: StockOnly(FakeERPNextAPI()))
    result = tools.run_lookups([lookup("stock", "RM-FST-M10B"), lookup("purchase_orders", "RM-FST-M10B")],
                               "staff", "PRD")
    assert [f.doctype for f in result.facts] == ["Stock"]
    assert result.not_connected == ["purchase orders of RM-FST-M10B"]


@pytest.mark.parametrize("code", ["RM-1; DROP TABLE items", "../../etc/passwd", "a b", "x" * 60, ""])
def test_odd_codes_never_reach_the_erp(code):
    assert clean_code(code) is None
    assert tools.run_lookups([lookup("stock", code)], "staff", "PRD").facts == []


def test_ordinary_codes_from_any_erp_are_accepted():
    for code in ("RM-FST-M10B", "100000123", "MAT_4711.A", "fg-br-220"):
        assert clean_code(code) == code.upper()


# ---------------------------------------------------------------- the whole flow with no ERP

@pytest.fixture(scope="module")
def client():
    clean_up()
    with TestClient(app) as c:
        yield c
    clean_up()


def test_a_live_data_question_goes_to_people_when_no_erp_is_connected(client, monkeypatch):
    import app.tickets.agent as agent
    monkeypatch.setattr(tools, "get_erp", NoErp)
    monkeypatch.setattr(agent, "get_erp", NoErp)
    h = auth(login(client, make_user("staff", "PRD"), GOOD_PASSWORD).json()["access_token"])
    resp = client.post("/tickets", headers=h, json={"subject": "M10 bolts",
                                                    "question": "How many RM-FST-M10B do we have in stock, available now?"})
    t = client.get(f"/tickets/{resp.json()['id']}", headers=h).json()
    assert t["status"] == "escalated"
    assert any("not connected" in m["body"] for m in t["messages"] if m["author_type"] == "ai")


# ---------------------------------------------------------------- Admin › ERP connection

@pytest.fixture
def saved_connection(monkeypatch):
    """Put back whatever ERP connection was saved before the test, and make sure a key exists."""
    if not get_settings().erp_secret_key.get_secret_value():
        monkeypatch.setattr(get_settings(), "erp_secret_key", SecretStr(Fernet.generate_key().decode()))
    with owner() as conn:
        before = conn.execute("SELECT * FROM erp_connection").fetchone()
        conn.execute("DELETE FROM erp_connection")
    yield
    with owner() as conn:
        conn.execute("DELETE FROM erp_connection")
        if before:
            cols = ", ".join(before)
            conn.execute(f"INSERT INTO erp_connection ({cols}) VALUES ({', '.join(['%s'] * len(before))})",
                         [Jsonb(v) if isinstance(v, dict) else v for v in before.values()])


@pytest.fixture
def admin_h(client):
    return auth(login(client, make_user("admin", "IT"), GOOD_PASSWORD).json()["access_token"])


def test_only_the_admin_can_see_the_erp_connection(client, saved_connection):
    h = auth(login(client, make_user("dept_head", "PRC"), GOOD_PASSWORD).json()["access_token"])
    assert client.get("/admin/erp", headers=h).status_code == 403
    assert client.put("/admin/erp", headers=h, json={"provider": "none"}).status_code == 403


def test_the_list_offers_every_erp_with_its_own_settings(client, admin_h):
    providers = {p["code"]: p for p in client.get("/admin/erp/providers", headers=admin_h).json()}
    assert providers["none"]["status"] == providers["erpnext"]["status"] == "tested"
    for code in ("odoo", "sap_s4hana", "sap_b1", "dynamics_bc", "autocount", "sql_account", "generic_rest", "file_import"):
        assert providers[code]["status"] == "built"
    assert {f["name"] for f in providers["sap_b1"]["fields"]} >= {"base_url", "company_db", "username", "password"}
    assert next(f for f in providers["sap_b1"]["fields"] if f["name"] == "password")["kind"] == "secret"


def test_each_erp_asks_for_its_own_settings(client, admin_h, saved_connection):
    resp = client.put("/admin/erp", headers=admin_h, json={"provider": "sap_b1", "values": {"base_url": "https://b1:50000"}})
    assert resp.status_code == 422 and "Fill in" in resp.json()["detail"]
    resp = client.put("/admin/erp", headers=admin_h, json={"provider": "odoo", "values": {"password": "x"}})
    assert resp.status_code == 422 and "Not a setting" in resp.json()["detail"]


@pytest.mark.parametrize("url", ["ftp://erp.example", "http://user:pw@erp.example", "http://erp.example/?x=1", "erp"])
def test_odd_erp_addresses_are_refused(client, admin_h, saved_connection, url):
    resp = client.put("/admin/erp", headers=admin_h, json={"provider": "erpnext", "values": {"base_url": url, "api_key": "k"},
                                                           "secrets": {"api_secret": "s"}})
    assert resp.status_code == 422


def test_secrets_are_stored_encrypted_and_never_sent_back(client, admin_h, saved_connection):
    body = {"provider": "sap_b1", "values": {"base_url": "https://b1server:50000", "company_db": "SBODEMOMY",
                                             "username": "manager"},
            "secrets": {"password": "very-secret-erp-password"}}
    resp = client.put("/admin/erp", headers=admin_h, json=body)
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert out["source"] == "database" and out["values"]["company_db"] == "SBODEMOMY"
    assert out["secrets_set"] == {"password": True} and "very-secret" not in resp.text
    with owner() as conn:
        row = conn.execute("SELECT api_secret_enc FROM erp_connection").fetchone()
        logged = conn.execute("SELECT details::text AS d FROM audit_log WHERE action = 'erp.connection_changed' "
                              "ORDER BY occurred_at DESC LIMIT 1").fetchone()
    assert "very-secret" not in row["api_secret_enc"]
    assert json.loads(decrypt(row["api_secret_enc"])) == {"password": "very-secret-erp-password"}
    assert "very-secret" not in logged["d"]

    # Changing only the address keeps the saved password
    body["values"]["base_url"] = "https://b1-new:50000"
    resp = client.put("/admin/erp", headers=admin_h, json={"provider": "sap_b1", "values": body["values"]})
    assert resp.status_code == 200 and resp.json()["secrets_set"] == {"password": True}


def test_no_erp_can_be_chosen_and_tested(client, admin_h, saved_connection):
    assert client.post("/admin/erp/test", headers=admin_h, json={"provider": "none"}).json()["ok"] is True
    resp = client.put("/admin/erp", headers=admin_h, json={"provider": "none"})
    assert resp.status_code == 200 and resp.json()["capabilities"] == []
