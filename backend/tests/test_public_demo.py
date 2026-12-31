"""A public demo where visitors change things, and which goes back to how it was."""

import time

import pytest
from fastapi.testclient import TestClient

from app import server
from app.config import Settings
from app.people import DEMO_ADMIN, put_demo_back
from tests.test_database import SETTINGS, database, owner  # noqa: F401, they are fixtures
from tests.test_demo_accounts import everything, try_all
from tests.test_server import SECRETS, client, log_in, report_ids, spent  # noqa: F401
from tests.test_types import HR
from tests.test_upload import annual_report, fake_embed, says

OPEN = SETTINGS.model_copy(update={"demo_admin": True, "demo_put_back_minutes": 60})


@pytest.fixture
def visitor(client, monkeypatch):  # noqa: F811
    """Signed in as the demo's Admin, on a server that puts itself back."""
    monkeypatch.setattr(server, "embed", fake_embed)
    monkeypatch.setattr(server, "ask_model", says("[]"))
    client.app.state.settings = client.app.state.door.settings = OPEN
    log_in(client, "admin")
    return client


def upload(visitor, path, group="Everyone"):
    headers = {"X-File-Name": path.name, "X-Group": group}
    answer = visitor.post("/reports", content=path.read_bytes(), headers=headers)
    if answer.status_code != 202:
        return answer.json()["detail"]
    end = time.time() + 20
    while time.time() < end:
        row = next(r for r in visitor.get("/reports").json() if r["id"] == answer.json()["id"])
        if row["state"] != "Loading":
            return row
        time.sleep(0.05)
    raise AssertionError("still loading")


def everything_added(owner):  # noqa: F811
    counts = ("reports", "passages", "vectors", "words", "names", "uploads", "groups", "users")
    return {name: owner.execute(f"select count(*) from {name}").fetchone()[0] for name in counts}


def change_a_lot(visitor, tmp_path):
    assert visitor.post("/groups", json={"name": "Visitors"}).status_code == 204
    assert visitor.post("/types", json=HR).status_code == 204
    wanted = {"username": "hana", "type": "HR manager"}
    assert visitor.post("/people", json=wanted).status_code == 201
    wanted = {"type": "Director", "active": True}
    assert visitor.put("/people/employee", json=wanted).status_code == 204
    assert upload(visitor, annual_report(tmp_path))["state"] == "Ready"


def wait_until_back(visitor):
    end = time.time() + 20
    while visitor.app.state.put_back_at and time.time() < end:
        time.sleep(0.05)
    end = time.time() + 20
    while len(visitor.get("/people").json()["people"]) > 3 and time.time() < end:
        time.sleep(0.05)


def test_the_first_change_starts_the_clock_and_then_all_of_it_goes(visitor, owner, tmp_path):  # noqa: F811
    before = everything(owner), everything_added(owner)
    assert visitor.app.state.put_back_at is None  # looking around does not start it
    change_a_lot(visitor, tmp_path)
    due = visitor.app.state.put_back_at
    assert 0 < due - time.time() <= 3600
    visitor.post("/groups", json={"name": "Later"})
    assert visitor.app.state.put_back_at == due  # nobody can keep it from going back

    visitor.app.state.put_back_at = time.time()
    visitor.app.state.new_upload.set()
    wait_until_back(visitor)
    assert (everything(owner), everything_added(owner)) == before
    assert try_all(visitor) == {200}
    log_in(visitor, "admin")
    assert [change["what"] for change in visitor.get("/people").json()["changes"]] == ["the demo"]


def test_the_button_does_the_same(visitor, owner, tmp_path):  # noqa: F811
    before = everything(owner), everything_added(owner)
    change_a_lot(visitor, tmp_path)
    assert visitor.post("/demo/put-back").status_code == 204
    assert (everything(owner), everything_added(owner)) == before


def test_each_start_puts_it_back(owner, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "get_settings", lambda: OPEN)
    monkeypatch.setattr(server, "embed", fake_embed)
    monkeypatch.setattr(server, "ask_model", says("[]"))
    before = everything(owner), everything_added(owner)
    with TestClient(server.app) as first:
        log_in(first, "admin")
        wait_until_back(first)
        change_a_lot(first, tmp_path)
    assert everything_added(owner) != before[1]
    with TestClient(server.app) as second:
        log_in(second, "admin")
        wait_until_back(second)
        assert (everything(owner), everything_added(owner)) == before


def test_the_first_reports_stay_as_they_are(visitor, owner, tmp_path):  # noqa: F811
    ids = report_ids(owner)
    before = everything_added(owner)
    marked = {"first_page": 1, "last_page": 1, "group": "Leadership"}
    for answer in (
        visitor.delete(f"/reports/{ids['ACME']}"),
        visitor.post(f"/reports/{ids['ACME']}/private-pages", json=marked),
    ):
        assert (answer.status_code, answer.json()["detail"]) == (403, server.BELONGS_TO_DEMO)
    row = upload(visitor, annual_report(tmp_path, subject="Acme Inc.", code="ACME"))
    assert (row["state"], row["note"]) == ("Needs attention", server.BELONGS_TO_DEMO)
    assert visitor.delete(f"/reports/{row['id']}").status_code == 204
    assert everything_added(owner) == before

    log_in(visitor, "manager")  # who is not told that a hidden report exists
    answer = visitor.delete(f"/reports/{ids['PAY']}")
    assert answer.json()["detail"] == "There is no such report."


def test_there_is_no_way_around_that(visitor, owner, tmp_path):  # noqa: F811
    def first_reports():
        return owner.execute(
            "select reports.id, code, period, file_name, groups_of(reports.id), count(passages.id), "
            "count(passages.group_id), min(passages.id) from reports "
            "left join passages on report_id = reports.id where not by_visitor "
            "group by reports.id order by reports.id"
        ).fetchall()

    before = first_reports()
    acme = annual_report(tmp_path, subject="Acme Inc.", code="ACME")
    newer = annual_report(tmp_path, subject="Acme Inc.", code="ACME", sales="999")
    for path, group in ((acme, "Everyone"), (newer, "Everyone"), (acme, "Finance")):
        assert upload(visitor, path, group)["state"] == "Needs attention"
    visitor.post("/groups", json={"name": "Visitors"})
    assert visitor.request("DELETE", "/groups/Everyone").status_code in (404, 405)
    types = {kind["name"]: kind["id"] for kind in visitor.get("/people").json()["types"]}
    for name in ("Office staff", "Report manager", "Admin"):
        assert visitor.delete(f"/types/{types[name]}").status_code == 400  # someone has it
    log_in(visitor, "employee")
    for path in before:
        assert visitor.delete(f"/reports/{path[0]}").status_code == 403
    assert first_reports() == before


def test_a_visitor_can_mark_and_remove_what_was_added(visitor, tmp_path):
    row = upload(visitor, annual_report(tmp_path))
    marked = {"first_page": 1, "last_page": 1, "group": "Leadership"}
    path = f"/reports/{row['id']}"
    assert visitor.post(f"{path}/private-pages", json=marked).status_code == 204
    assert visitor.delete(path).status_code == 204


def test_only_so_many_reports_can_be_added(visitor, tmp_path):
    visitor.app.state.settings = OPEN.model_copy(update={"demo_uploads_most": 1})
    first = annual_report(tmp_path)
    row = upload(visitor, first)
    assert "it is full" in upload(
        visitor, annual_report(tmp_path, subject="Beta Inc.", code="BETA")
    )
    assert visitor.delete(f"/reports/{row['id']}").status_code == 204
    assert upload(visitor, first)["state"] == "Ready"


def test_a_visitor_cannot_lock_everyone_out(visitor):
    added = visitor.post("/people", json={"username": "eve", "type": "Admin"}).json()
    types = {t["name"]: t for t in visitor.get("/people").json()["types"]}
    assert visitor.post("/types", json={**HR, "name": "Boss", "role": "Admin"}).status_code == 204
    assert visitor.put("/people/eve", json={"type": "Boss", "active": True}).status_code == 204
    signed = visitor.post(
        "/sign-in", json={"username": "eve", "password": added["temporary_password"]}
    )
    wanted = {"old": added["temporary_password"], "new": "a long enough password 1"}
    assert signed.status_code == 200
    assert visitor.post("/password", json=wanted).status_code == 204
    for name, kind, active in (
        (DEMO_ADMIN, "Admin", False),
        (DEMO_ADMIN, "Office staff", True),
        ("employee", "Office staff", False),
    ):
        answer = visitor.put(f"/people/{name}", json={"type": kind, "active": active})
        assert answer.status_code == 400
    weaker = {"name": "Admin", "role": "Employee", "groups": []}
    assert visitor.put(f"/types/{types['Admin']['id']}", json=weaker).status_code == 400
    assert try_all(visitor) == {200}


def test_putting_it_back_while_a_report_is_read(visitor, owner, tmp_path, monkeypatch):  # noqa: F811
    before = everything_added(owner)

    def slow(texts, settings):
        with server.owner_connection(OPEN) as other:
            put_demo_back(other, OPEN, DEMO_ADMIN)
        return fake_embed(texts, settings)

    monkeypatch.setattr(server, "embed", slow)
    path = annual_report(tmp_path)
    headers = {"X-File-Name": path.name, "X-Group": "Everyone"}
    assert visitor.post("/reports", content=path.read_bytes(), headers=headers).status_code == 202
    end = time.time() + 20
    while everything_added(owner) != before and time.time() < end:
        time.sleep(0.05)
    assert everything_added(owner) == before
    monkeypatch.setattr(server, "embed", fake_embed)
    assert upload(visitor, path)["state"] == "Ready"  # the next one is read as usual
    assert spent(owner) <= 2 * OPEN.agent_max_cost


def test_one_server_leaves_an_idle_database_alone(owner):  # noqa: F811
    assert server.seconds_until_work(owner, None) is None
    assert 55 < server.seconds_until_work(owner, time.time() + 60) <= 60
    assert server.seconds_until_work(owner, time.time() - 60) == 1


def test_a_public_demo_must_go_back_if_strangers_can_change_it():
    public = SECRETS | {"demo_login": True}
    with pytest.raises(ValueError, match="for good"):
        Settings(_env_file=None, **public)
    Settings(_env_file=None, **public, allow_changes=False)
    Settings(_env_file=None, **public, demo_put_back_minutes=60)
