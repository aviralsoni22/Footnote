"""Types give access, against a real Postgres: the move to them, and what an admin does with them."""

import shutil

import psycopg
import pytest

from app import database as app_database
from app import server
from app.migrate import MIGRATIONS, migrate
from tests.test_database import VECTORS, database, owner  # noqa: F401, they are fixtures
from tests.test_manage_people import change, use_cookie
from tests.test_server import Vectors, ask, model, report_ids, send
from tests.test_sign_in import client, sign_in  # noqa: F401

BEFORE = """
insert into offices (name) values ('One'), ('Two');
insert into roles (name, may_manage_reports, may_manage_people)
    values ('Employee', false, false), ('Admin', true, true);
insert into groups (office_id, name) values (1, 'Everyone'), (1, 'Finance'), (2, 'Everyone');
insert into users (office_id, username, role) values
    (1, 'ana', 'Admin'), (1, 'ben', 'Employee'), (1, 'cy', 'Employee'), (1, 'dan', 'Employee'),
    (1, 'eli', 'Employee'), (2, 'fay', 'Employee');
insert into user_groups values (1, 1), (1, 2), (2, 1), (3, 1), (3, 2), (4, 2), (4, 1), (6, 3);
"""
ACCESS = (
    "select username, {} as role, array(select group_id from user_groups where user_id = users.id "
    "order by group_id) from users {} order by username"
)


def test_everyone_keeps_exactly_the_access_they_had(owner, tmp_path):  # noqa: F811
    owner.execute("drop schema public cascade; create schema public")
    for path in sorted(MIGRATIONS.glob("*.sql")):
        if path.name < "013":
            shutil.copy(path, tmp_path)
    migrate(owner, tmp_path)
    owner.execute(BEFORE)
    before = owner.execute(ACCESS.format("role", "")).fetchall()
    assert migrate(owner)[0] == "013_types.sql"
    after = owner.execute(ACCESS.format("types.role", "join types on types.id = type_id"))
    assert after.fetchall() == before
    names = owner.execute("select username, name from users join types on types.id = type_id")
    assert dict(names.fetchall()) == {
        "ana": "Admin",
        "ben": "Employee, Everyone",
        "cy": "Employee, Everyone and Finance",
        "dan": "Employee, Everyone and Finance",
        "eli": "Employee, no group",
        "fay": "Employee",
    }


HR = {"name": "HR manager", "role": "Employee", "groups": ["Everyone", "Leadership"]}


def codes(client):  # noqa: F811
    return {report["code"] for report in client.get("/reports").json()}


def type_id(client, name):  # noqa: F811
    return next(
        kind["id"] for kind in client.get("/people").json()["types"] if kind["name"] == name
    )


def test_an_admin_makes_a_type_and_a_change_counts_on_the_next_click(client):  # noqa: F811
    sign_in(client, "employee")
    employee = client.cookies["session"]
    sign_in(client, "ana")
    admin = client.cookies["session"]
    assert client.post("/types", json=HR).status_code == 204
    assert change(client, "employee", type="HR manager").status_code == 204
    use_cookie(client, employee)
    assert codes(client) == {"ACME", "KO", "PAY"}
    use_cookie(client, admin)
    wanted = {"name": "HR", "role": "Report manager", "groups": ["Everyone"]}
    assert client.put(f"/types/{type_id(client, 'HR manager')}", json=wanted).status_code == 204
    use_cookie(client, employee)
    assert codes(client) == {"ACME", "KO"}
    me = client.get("/me").json()
    assert (me["type"], me["may_manage_reports"], me["groups"]) == ("HR", True, ["Everyone"])


def test_a_saved_answer_never_reaches_someone_who_lost_the_access(client, owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "embed", lambda *given, **options: Vectors(VECTORS[:1]))
    monkeypatch.setattr(app_database, "embed", lambda *given, **options: Vectors(VECTORS[:1]))
    monkeypatch.setattr(server, "ask_model", model("It is 555 million [BUDG-2026-1-1]."))
    budget, question = [report_ids(owner)["BUDG"]], "What is the revenue target?"
    sign_in(client, "manager")
    manager = client.cookies["session"]
    assert "555" in str(ask(client, budget, question))
    assert "saved_seconds_ago" in str(ask(client, budget, question))
    sign_in(client, "ana")
    admin = client.cookies["session"]
    wanted = {"name": "Report manager", "role": "Report manager", "groups": ["Everyone"]}
    client.put(f"/types/{type_id(client, 'Report manager')}", json=wanted)
    use_cookie(client, manager)
    assert "555" not in str(ask(client, budget, question))
    use_cookie(client, admin)
    wanted["groups"] = ["Everyone", "Finance"]
    client.put(f"/types/{type_id(client, 'Report manager')}", json=wanted)
    use_cookie(client, manager)
    assert "555" in str(ask(client, budget, question))


def test_what_the_page_says_about_a_role_is_what_the_server_does(client, owner):  # noqa: F811
    sign_in(client, "ana")
    admin = client.cookies["session"]
    roles = client.get("/people").json()["roles"]
    ids = report_ids(owner)
    reports = [ids["ACME"], ids["KO"], ids["KO"]]
    assert [role["name"] for role in roles] == ["Employee", "Report manager", "Admin"]
    sign_in(client, "employee")
    employee = client.cookies["session"]
    for role in roles:
        use_cookie(client, admin)
        kind = type_id(client, "Office staff")
        wanted = {"name": "Office staff", "role": role["name"], "groups": ["Everyone"]}
        assert client.put(f"/types/{kind}", json=wanted).status_code == 204
        use_cookie(client, employee)
        may_upload = send(client, b"words", "old.doc").status_code != 403  # 400: it cannot be read
        may_remove = client.delete(f"/reports/{reports[-1]}").status_code != 403
        reports.pop()
        may_manage = client.get("/people").status_code != 403
        assert (may_upload, may_remove) == (role["may_manage_reports"],) * 2
        assert may_manage == role["may_manage_people"]


def test_bad_types_change_nothing(client, owner):  # noqa: F811
    sign_in(client, "ana")
    everything = (
        "select (select json_agg(types) from types), (select json_agg(g) from type_groups g)"
    )
    before = owner.execute(everything).fetchone()
    for wrong in (
        {"name": " "},
        {"name": "x" * 41},
        {"name": "director"},
        {"role": "King"},
        {"groups": ["No"]},
    ):
        assert client.post("/types", json={**HR, **wrong}).status_code == 400
        assert (
            client.put(
                f"/types/{type_id(client, 'Office staff')}", json={**HR, **wrong}
            ).status_code
            == 400
        )
    assert client.put("/types/999", json=HR).status_code == 400
    refused = client.delete(f"/types/{type_id(client, 'Office staff')}")
    assert (refused.status_code, "employee" in refused.text) == (400, True)
    assert owner.execute(everything).fetchone() == before
    assert client.delete(f"/types/{type_id(client, 'Director')}").status_code == 204


def test_every_change_is_recorded_for_ever(client, owner):  # noqa: F811
    sign_in(client, "ana")
    client.post("/types", json=HR)
    change(client, "employee", type="HR manager")
    client.put(f"/types/{type_id(client, 'HR manager')}", json={**HR, "groups": ["Everyone"]})
    changes = client.get("/people").json()["changes"]
    assert [(c["who"], c["what"], c["before"], c["after"]) for c in changes[:3]] == [
        (
            "ana",
            "type HR manager",
            "HR manager: Employee, reads Everyone, Leadership",
            "HR manager: Employee, reads Everyone",
        ),
        ("ana", "employee", "Office staff", "HR manager"),
        ("ana", "type HR manager", "", "HR manager: Employee, reads Everyone, Leadership"),
    ]
    for command in ("delete from", "update", "truncate"):
        rest = " set who = 'nobody'" if command == "update" else ""
        with pytest.raises(psycopg.errors.RaiseException):
            owner.execute(f"{command} access_changes{rest}")


def test_the_page_shows_the_last_login(client):  # noqa: F811
    sign_in(client, "employee")
    sign_in(client, "ana")
    seen = {p["username"]: p["last_login"] for p in client.get("/people").json()["people"]}
    assert seen["employee"] and seen["ana"] and not seen["manager"]


def test_an_admin_cannot_widen_their_own_access(client, owner):  # noqa: F811
    narrow = {"name": "Admin", "role": "Admin", "groups": ["Everyone"]}
    owner.execute(
        "delete from type_groups using types, groups where types.id = type_id "
        "and groups.id = group_id and types.name = 'Admin' and groups.name <> 'Everyone'"
    )
    sign_in(client, "ana")
    assert client.post("/groups", json={"name": "Legal"}).status_code == 204
    own = f"/types/{type_id(client, 'Admin')}"
    for groups in (["Everyone", "Leadership"], ["Everyone", "Legal"], []):
        assert client.put(own, json={**narrow, "groups": groups}).status_code == 400
    assert client.put(own, json={**narrow, "role": "Employee"}).status_code == 400
    assert client.put(own, json={**narrow, "name": "Office admin"}).status_code == 204
    assert client.get("/me").json()["groups"] == ["Everyone"]

    # Another admin can. The record shows who made that admin, and who changed whom.
    wide = {"name": "Second admin", "role": "Admin", "groups": ["Everyone", "Leadership"]}
    assert client.post("/types", json=wide).status_code == 204
    assert change(client, "manager", type="Second admin").status_code == 204
    sign_in(client, "manager")
    assert change(client, "ana", type="Second admin").status_code == 204
    changes = client.get("/people").json()["changes"]
    assert [(c["who"], c["what"], c["after"]) for c in changes[:3]] == [
        ("manager", "ana", "Second admin"),
        ("ana", "manager", "Second admin"),
        ("ana", "type Second admin", "Second admin: Admin, reads Everyone, Leadership"),
    ]
