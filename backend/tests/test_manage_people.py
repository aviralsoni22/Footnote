"""An admin adds, changes and switches off people, against a real Postgres."""

import logging

from app import server
from tests.test_database import database, owner  # noqa: F401, they are fixtures
from tests.test_server import ask, model, report_ids, spent
from tests.test_sign_in import GOOD, NEW, REAL, client, sign_in, use  # noqa: F401

STAFF = {"role": "Employee", "groups": ["Everyone"]}
ROUTES = [
    ("GET", "/people", None),
    ("POST", "/people", {"username": "ben", **STAFF}),
    ("PUT", "/people/employee", {"role": "Admin", "groups": ["Leadership"], "active": True}),
    ("POST", "/people/ana/temporary-password", None),
    ("POST", "/groups", {"name": "Legal"}),
]


def rights(owner):  # noqa: F811
    return owner.execute(
        "select username, role, active, session_version from users order by username"
    ).fetchall()


def use_cookie(client, cookie):  # noqa: F811
    client.cookies.clear()
    client.cookies.set("session", cookie)


def change(client, username, **wanted):  # noqa: F811
    return client.put(f"/people/{username}", json={**STAFF, "active": True, **wanted})


def test_an_admin_adds_a_person_who_chooses_a_password(client):  # noqa: F811
    sign_in(client, "ana")
    added = client.post("/people", json={"username": " Ben ", **STAFF})
    assert (added.status_code, added.json()["username"]) == (201, "ben")
    listed = client.get("/people").json()
    ben = next(person for person in listed["people"] if person["username"] == "ben")
    assert ben == {
        "username": "ben",
        "role": "Employee",
        "active": True,
        "has_password": True,
        "must_change_password": True,
        "groups": ["Everyone"],
    }
    assert listed["groups"] == ["Everyone", "Finance", "Leadership"]
    temporary = added.json()["temporary_password"]
    assert temporary not in str(listed)

    assert sign_in(client, "ben", temporary).json()["must_change_password"]
    assert client.post("/password", json={"old": temporary, "new": NEW}).status_code == 204
    assert {r["code"] for r in client.get("/reports").json()} == {"ACME", "KO"}
    assert sign_in(client, "ben", temporary).status_code == 403


def test_nobody_else_can_use_these_routes(client, owner):  # noqa: F811
    before = rights(owner)
    for name in (None, "employee", "manager"):
        client.cookies.clear()
        if name:
            sign_in(client, name)
        for method, path, body in ROUTES:
            assert client.request(method, path, json=body).status_code == (403 if name else 401)
    sign_in(client, "ana")
    use(client, REAL.model_copy(update={"allow_changes": False}))
    for method, path, body in ROUTES:
        assert client.request(method, path, json=body).status_code == 403
    assert rights(owner) == before


def test_less_rights_count_at_once(client):  # noqa: F811
    sign_in(client, "manager")
    cookie = client.cookies["session"]
    assert "BUDG" in {r["code"] for r in client.get("/reports").json()}
    sign_in(client, "ana")
    assert change(client, "manager").status_code == 204
    use_cookie(client, cookie)
    assert client.get("/reports").status_code == 401
    client.cookies.clear()
    assert sign_in(client, "manager").json()["may_manage_reports"] is False
    assert {r["code"] for r in client.get("/reports").json()} == {"ACME", "KO"}


def test_someone_switched_off_is_out_at_once_and_can_come_back(client):  # noqa: F811
    sign_in(client, "employee")
    cookie = client.cookies["session"]
    sign_in(client, "ana")
    assert change(client, "employee", active=False).status_code == 204
    admin = client.cookies["session"]
    use_cookie(client, cookie)
    assert client.get("/me").status_code == 401
    assert sign_in(client, "employee").status_code == 403
    use_cookie(client, admin)
    assert change(client, "employee").status_code == 204
    assert sign_in(client, "employee").status_code == 200


def test_the_last_admin_stays(client, owner):  # noqa: F811
    sign_in(client, "ana")
    before = rights(owner)
    # The demo's admin has no password, so ana is the only one who can sign in.
    for wanted in ({"role": "Admin", "active": False}, {"role": "Employee"}):
        refused = change(client, "ana", **wanted)
        assert (refused.status_code, "last admin" in refused.text) == (400, True)
    assert rights(owner) == before
    assert change(client, "manager", role="Admin").status_code == 204
    assert change(client, "ana").status_code == 204


def test_a_forgotten_password(client):  # noqa: F811
    sign_in(client, "ana")
    given = client.post("/people/employee/temporary-password").json()["temporary_password"]
    assert client.post("/people/ana/temporary-password").status_code == 400  # needs the old one
    assert client.post("/people/nobody/temporary-password").status_code == 400
    assert sign_in(client, "employee").status_code == 403
    assert sign_in(client, "employee", given).json()["must_change_password"]


def test_bad_changes_change_nothing(client, owner):  # noqa: F811
    sign_in(client, "ana")
    before = rights(owner)
    for wanted in (
        {"username": "EMPLOYEE"},
        {"username": "ben@example.com"},
        {"username": "ben", "role": "King"},
        {"username": "ben", "groups": ["Everyone", "Nowhere"]},
    ):
        assert client.post("/people", json={**STAFF, **wanted}).status_code == 400
    assert change(client, "employee", groups=["Nowhere"]).status_code == 400
    assert client.post("/groups", json={"name": " everyone "}).status_code == 400
    assert client.post("/groups", json={"name": " "}).status_code == 400
    assert rights(owner) == before


def test_an_admin_sees_only_their_own_office(client, owner):  # noqa: F811
    owner.execute("insert into offices (name) values ('Other')")
    owner.execute(
        "insert into users (office_id, username, role) "
        "select id, 'eve', 'Employee' from offices where name = 'Other'"
    )
    sign_in(client, "ana")
    assert "eve" not in client.get("/people").text
    assert change(client, "eve").status_code == 400
    assert client.post("/people/eve/temporary-password").status_code == 400


def test_a_new_group_can_be_given(client):  # noqa: F811
    sign_in(client, "ana")
    assert client.post("/groups", json={"name": " Legal  team "}).status_code == 204
    assert change(client, "employee", groups=["Everyone", "Legal team"]).status_code == 204
    assert sign_in(client, "employee").json()["groups"] == ["Everyone", "Legal team"]


def test_spending_counts_for_each_real_person(client, owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "ask_model", model("Revenue was 331,839 million [ACME-2026-1-1]."))
    sign_in(client, "employee")
    ask(client, [report_ids(owner)["ACME"]])
    client.cookies.clear()  # does not start the daily limit again, as it does in the demo
    sign_in(client, "employee")
    ask(client, [report_ids(owner)["ACME"]], "What was revenue at Acme?")
    people = owner.execute("select person from spending where person <> ''").fetchall()
    assert people == [("employee",)]
    assert spent(owner) > 0


def test_who_changed_whom_is_logged_without_the_password(client, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    sign_in(client, "ana")
    given = client.post("/people", json={"username": "ben", **STAFF}).json()["temporary_password"]
    change(client, "ben", active=False)
    assert "ana added ben" in caplog.text and "ana changed ben" in caplog.text
    assert given not in caplog.text and GOOD not in caplog.text
