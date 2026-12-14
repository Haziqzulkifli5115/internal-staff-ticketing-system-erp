"""The permission table from the proposal (Section 3), checked inside the real database.

Run from the backend folder:  python -m pytest -v
"""

import pytest
from psycopg.errors import InsufficientPrivilege

# ---------------------------------------------------------------- who sees which documents

EXPECTED_DOCUMENTS = {
    None: set(),                                                     # not logged in
    "staff_prc": {"general", "prc_dept"},
    "staff_fin": {"general", "hr_restricted"},                       # named on the restricted HR file
    "eng": {"general", "qua_tech"},                                  # technical docs from any department
    "rep_prc": {"general", "prc_dept", "prc_conf", "prc_pending"},
    "head_prc": {"general", "prc_dept", "prc_conf", "prc_pending"},
    "head_fin": {"general"},
    "mgmt": {"general", "prc_dept", "qua_tech", "prc_conf"},         # all approved, except restricted
    "admin": {"general"},                                            # manages accounts, not content
}


@pytest.mark.parametrize("person", list(EXPECTED_DOCUMENTS))
def test_documents_each_role_can_see(world, person):
    world.as_user(person)
    assert world.visible_docs() == EXPECTED_DOCUMENTS[person]


@pytest.mark.parametrize("person, chunks", [("staff_prc", 0), ("eng", 0), ("rep_prc", 1), ("mgmt", 1), (None, 0)])
def test_ai_search_chunks_follow_their_document(world, person, chunks):
    """The AI searches chunks, so it can only find what the person asking may read."""
    world.as_user(person)
    rows = world.q("SELECT count(*) AS n FROM document_chunks WHERE document_id = %s", (world.docs["prc_conf"],))
    assert rows[0]["n"] == chunks


# ---------------------------------------------------------------- who sees which tickets

EXPECTED_TICKETS = {
    None: set(),
    "staff_prc": {"tk_fin"},          # own ticket
    "staff_fin": set(),               # Finance staff, not rep or head
    "eng": {"tk_prc"},
    "rep_prc": {"tk_prc"},            # Procurement queue
    "head_prc": {"tk_prc"},
    "head_fin": {"tk_fin"},           # Finance queue
    "mgmt": {"tk_fin", "tk_prc"},
    "admin": set(),                   # only counts, see test_admin_sees_counts_only
}


@pytest.mark.parametrize("person", list(EXPECTED_TICKETS))
def test_tickets_each_role_can_see(world, person):
    world.as_user(person)
    assert world.visible_tickets() == EXPECTED_TICKETS[person]


@pytest.mark.parametrize("person, messages", [
    ("staff_prc", {"answer"}),                      # requester: no internal notes
    ("head_fin", {"answer", "internal note"}),
    ("mgmt", {"answer", "internal note"}),
])
def test_internal_notes_hidden_from_requester(world, person, messages):
    world.as_user(person)
    assert world.visible_messages() == messages


def test_admin_sees_counts_only(world):
    world.as_user("admin")
    assert world.q("SELECT * FROM ticket_status_summary()")
    world.as_user("staff_prc")
    assert world.q("SELECT * FROM ticket_status_summary()") == []


# ---------------------------------------------------------------- things that must be refused

def blocked(world, person, query, params=()):
    world.as_user(person)
    with pytest.raises(InsufficientPrivilege), world.conn.transaction():
        world.q(query, params)


def test_requester_cannot_raise_own_priority(world):
    blocked(world, "staff_prc", "UPDATE tickets SET priority = 'critical' WHERE id = %s", (world.tickets["tk_fin"],))


def test_requester_cannot_move_ticket_to_other_department(world):
    blocked(world, "staff_prc", "UPDATE tickets SET department_id = %s WHERE id = %s",
            (world.departments["HR"], world.tickets["tk_fin"]))


def test_requester_cannot_set_in_progress(world):
    blocked(world, "staff_prc", "UPDATE tickets SET status = 'in_progress' WHERE id = %s", (world.tickets["tk_fin"],))


def test_cannot_open_ticket_for_someone_else(world):
    blocked(world, "staff_prc", "INSERT INTO tickets (requester_id, subject, question) VALUES (%s, 'abc', 'some question')",
            (world.users["eng"],))


def test_cannot_open_ticket_with_own_priority(world):
    blocked(world, "staff_prc",
            "INSERT INTO tickets (requester_id, subject, question, priority) VALUES (%s, 'abc', 'some question', 'critical')",
            (world.users["staff_prc"],))


def test_staff_cannot_upload_documents(world):
    blocked(world, "staff_prc", "INSERT INTO documents (title, department_id, uploaded_by) VALUES ('x doc', %s, %s)",
            (world.departments["PRC"], world.users["staff_prc"]))


def test_rep_cannot_upload_for_another_department(world):
    blocked(world, "rep_prc", "INSERT INTO documents (title, department_id, uploaded_by) VALUES ('x doc', %s, %s)",
            (world.departments["FIN"], world.users["rep_prc"]))


def test_rep_cannot_approve_documents(world):
    blocked(world, "rep_prc",
            "UPDATE documents SET status = 'approved', approved_by = %s, approved_at = now() WHERE id = %s",
            (world.users["rep_prc"], world.docs["prc_pending"]))


def test_user_cannot_post_as_the_ai(world):
    blocked(world, "staff_prc", "INSERT INTO ticket_messages (ticket_id, author_type, body) VALUES (%s, 'ai', 'fake')",
            (world.tickets["tk_fin"],))


def test_requester_cannot_write_internal_notes(world):
    blocked(world, "staff_prc",
            """INSERT INTO ticket_messages (ticket_id, author_type, author_id, body, is_internal)
               VALUES (%s, 'requester', %s, 'hi', true)""", (world.tickets["tk_fin"], world.users["staff_prc"]))


def test_users_cannot_write_search_chunks(world):
    blocked(world, "rep_prc", "INSERT INTO document_chunks (document_id, chunk_index, content) VALUES (%s, 9, 'x')",
            (world.docs["prc_dept"],))


def test_head_cannot_give_access_to_another_departments_data(world):
    blocked(world, "head_prc",
            """INSERT INTO access_grants (user_id, department_id, max_sensitivity, reason, granted_by, expires_at)
               VALUES (%s, %s, 'confidential', 'not mine to give', %s, now() + interval '7 days')""",
            (world.users["eng"], world.departments["FIN"], world.users["head_prc"]))


def test_audit_log_cannot_be_changed(world):
    world.as_user("mgmt")
    world.q("INSERT INTO audit_log (actor_id, action) VALUES (%s, 'test.entry')", (world.users["mgmt"],))
    blocked(world, "mgmt", "UPDATE audit_log SET action = 'test.changed' WHERE action = 'test.entry'")
    blocked(world, "mgmt", "DELETE FROM audit_log WHERE action = 'test.entry'")


def test_nothing_allowed_without_login(world):
    blocked(world, None, "INSERT INTO tickets (requester_id, subject, question) VALUES (%s, 'abc', 'some question')",
            (world.users["staff_prc"],))


# ---------------------------------------------------------------- things that must work

def test_requester_can_close_own_ticket(world):
    world.as_user("staff_prc")
    with world.conn.transaction(force_rollback=True):
        world.q("UPDATE tickets SET status = 'closed', answer_accepted = true WHERE id = %s", (world.tickets["tk_fin"],))
        assert world.q("SELECT status FROM tickets WHERE id = %s", (world.tickets["tk_fin"],))[0]["status"] == "closed"


def test_rep_can_reroute_wrongly_classified_ticket(world):
    world.as_user("rep_prc")
    with world.conn.transaction(force_rollback=True):
        world.q("UPDATE tickets SET department_id = %s WHERE id = %s", (world.departments["QUA"], world.tickets["tk_prc"]))


def test_head_approval_makes_document_visible_to_department(world):
    with world.conn.transaction(force_rollback=True):
        world.as_user("head_prc")
        world.q("UPDATE documents SET status = 'approved', approved_by = %s, approved_at = now() WHERE id = %s",
                (world.users["head_prc"], world.docs["prc_pending"]))
        world.as_user("staff_prc")
        assert "prc_pending" in world.visible_docs()


def test_project_grant_opens_confidential_until_it_expires(world):
    grant = """INSERT INTO access_grants (user_id, department_id, max_sensitivity, reason, granted_by, expires_at, created_at)
               VALUES (%s, %s, 'confidential', 'Bracket cost project', %s, %s, now() - interval '30 days')"""
    with world.conn.transaction(force_rollback=True):
        world.as_user("head_prc")
        world.q(grant, (world.users["eng"], world.departments["PRC"], world.users["head_prc"], "tomorrow"))
        world.as_user("eng")
        assert {"prc_conf", "prc_dept"} <= world.visible_docs()
    with world.conn.transaction(force_rollback=True):
        world.as_user("head_prc")
        world.q(grant, (world.users["eng"], world.departments["PRC"], world.users["head_prc"], "yesterday"))
        world.as_user("eng")
        assert "prc_conf" not in world.visible_docs()
