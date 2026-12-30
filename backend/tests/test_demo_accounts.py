"""The demo's three accounts. Everyone can read their passwords, so they must work only in a demo."""

import pytest

from app.load import DEMO, add_demo_passwords
from app.passwords import check_new, set_password
from app.people import make_admin
from tests.test_database import SETTINGS, database, owner  # noqa: F401, they are fixtures
from tests.test_server import PASSWORDS, client, log_in  # noqa: F401
from tests.test_sign_in import GOOD, NEW, sign_in
from tests.test_types import HR, codes

WITH_ADMIN = SETTINGS.model_copy(update={"demo_admin": True})
NO_DEMO = SETTINGS.model_copy(update={"demo_login": False})


def use(client, settings):  # noqa: F811
    client.app.state.settings = client.app.state.door.settings = settings


def try_all(client):  # noqa: F811
    typed = [{"username": name, "password": password} for name, password in PASSWORDS.items()]
    return {client.post("/sign-in", json=account).status_code for account in typed}


def passwords(owner):  # noqa: F811
    return owner.execute("select count(*) from passwords").fetchone()[0]


def test_the_login_screen_shows_accounts_that_work(client):  # noqa: F811
    shown = client.get("/demo-accounts").json()
    assert [account["type"] for account in shown] == ["Office staff", "Report manager", "Admin"]
    for account in shown:
        assert client.post("/sign-in", json=account).json()["type"] == account["type"]


def test_without_the_setting_they_are_worth_nothing(client):  # noqa: F811
    log_in(client, "admin")
    use(client, NO_DEMO)
    assert client.get("/reports").status_code == 401  # a login from before
    assert client.get("/demo-accounts").json() == []
    assert try_all(client) == {403}


def test_they_stop_as_soon_as_a_real_person_has_a_password(client, owner):  # noqa: F811
    log_in(client, "admin")
    make_admin(owner, SETTINGS, "ana", GOOD)
    assert client.get("/reports").status_code == 401
    assert client.get("/demo-accounts").json() == []
    assert try_all(client) == {403}


def test_the_passwords_get_only_into_a_demo(owner):  # noqa: F811
    owner.execute("delete from passwords")
    add_demo_passwords(owner, NO_DEMO)
    assert passwords(owner) == 0
    make_admin(owner, SETTINGS, "ana", GOOD)
    add_demo_passwords(owner, SETTINGS)
    assert passwords(owner) == 1


def test_a_name_from_the_demo_can_become_a_real_person(client, owner):  # noqa: F811
    make_admin(owner, SETTINGS, "admin", GOOD)
    use(client, NO_DEMO)
    assert try_all(client) == {403}
    assert client.post("/sign-in", json={"username": "admin", "password": GOOD}).status_code == 200


def test_a_visitor_cannot_lock_the_others_out(client):  # noqa: F811
    log_in(client, "employee")
    wanted = {"old": PASSWORDS["employee"], "new": NEW}
    assert client.post("/password", json=wanted).status_code == 403
    log_in(client, "employee")


@pytest.mark.parametrize("person", DEMO["people"], ids=lambda person: person["username"])
def test_they_keep_the_normal_rules(person):
    check_new(person["password"], person["username"], SETTINGS.password_least_characters)
    assert set_password.__defaults__ == (False, False)  # nobody is a dummy by accident


def everything(owner):  # noqa: F811
    return owner.execute(
        "select username, name, role, active, is_dummy, array(select group_id from user_groups "
        "where user_id = users.id order by 1) from users join types on types.id = type_id order by 1"
    ).fetchall(), owner.execute("select name, role from types order by name").fetchall()


def test_the_demo_admin_needs_a_setting_of_its_own(client):  # noqa: F811
    log_in(client, "admin")
    assert client.get("/me").json()["may_manage_people"] is False
    for path in ("/people", "/types", "/demo/put-back"):
        assert client.post(path, json={**HR, "username": "ben", "type": "Admin"}).status_code == 403


def test_a_person_added_in_the_demo_is_a_demo_person(client, owner):  # noqa: F811
    before = everything(owner)
    use(client, WITH_ADMIN)
    log_in(client, "admin")
    assert client.post("/types", json=HR).status_code == 204
    added = client.post("/people", json={"username": "hana", "type": "HR manager"}).json()
    assert sign_in(client, "hana", added["temporary_password"]).json()["must_change_password"]
    wanted = {"old": added["temporary_password"], "new": NEW}
    assert client.post("/password", json=wanted).status_code == 204
    assert codes(client) == {"ACME", "KO", "PAY"}
    hana = client.cookies["session"]
    assert try_all(client) == {200}  # the three still work

    # She stops together with the demo.
    use(client, NO_DEMO)
    assert sign_in(client, "hana", NEW).status_code == 403
    client.cookies.set("session", hana)
    assert client.get("/reports").status_code == 401

    use(client, WITH_ADMIN)
    log_in(client, "admin")
    assert client.post("/people/manager/temporary-password").status_code == 400
    client.put("/people/employee", json={"type": "Director", "active": False})
    for group in ("Unused", "Used"):
        assert client.post("/groups", json={"name": group}).status_code == 204
    owner.execute(
        "update passages set group_id = (select id from groups where name = 'Used') "
        "where id = (select min(id) from passages)"
    )
    assert client.post("/demo/put-back").status_code == 204
    names = [name for [name] in owner.execute("select name from groups")]
    assert "Used" in names and "Unused" not in names  # a page still needs that one
    assert everything(owner) == before
    assert try_all(client) == {200}


def test_real_people_are_never_put_back(client, owner):  # noqa: F811
    make_admin(owner, SETTINGS, "ana", GOOD)
    before = everything(owner)
    use(client, WITH_ADMIN)
    sign_in(client, "ana")
    assert client.post("/demo/put-back").status_code == 403
    assert everything(owner) == before
