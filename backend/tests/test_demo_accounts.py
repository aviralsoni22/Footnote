"""The demo's three accounts. Everyone can read their passwords, so they must work only in a demo."""

import pytest

from app.load import DEMO, add_demo_passwords
from app.passwords import check_new, set_password
from app.people import make_admin
from tests.test_database import SETTINGS, database, owner  # noqa: F401, they are fixtures
from tests.test_server import PASSWORDS, client, log_in  # noqa: F401
from tests.test_sign_in import GOOD, NEW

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
