"""Signing in with a password, against a real Postgres."""

import logging

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import server
from app.config import Settings
from app.passwords import Hasher
from app.people import make_admin, set_password
from tests.test_database import SETTINGS, database, owner  # noqa: F401, they are fixtures

GOOD, NEW = "seven brown horses run", "eight green boats float"
OLD_COST = SETTINGS.model_copy(update={"password_memory_kib": 64, "password_rounds": 1})
REAL = SETTINGS.model_copy(update={"demo_login": False, "password_memory_kib": 128})
WITH_SECRETS = REAL.model_copy(
    update={"page_secret": SecretStr("p" * 32), "session_secret": SecretStr("s" * 32)}
)


@pytest.fixture
def client(owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "get_settings", lambda: REAL)
    make_admin(owner, OLD_COST, "ana", GOOD)
    hashed = Hasher(OLD_COST).hash(GOOD)
    for name in ("employee", "manager"):
        [user_id] = owner.execute("select id from users where username = %s", [name]).fetchone()
        set_password(owner, user_id, hashed)
    with TestClient(server.app, raise_server_exceptions=False) as client:
        yield client


def use(client, settings):
    client.app.state.settings = client.app.state.door.settings = settings


def sign_in(client, username="employee", password=GOOD, address="203.0.113.1"):
    headers = {"x-page-secret": "p" * 32, "x-visitor-address": address}
    return client.post(
        "/sign-in", json={"username": username, "password": password}, headers=headers
    )


def still_waiting(owner):  # noqa: F811
    """A slow computer must not use up a wait of one second."""
    owner.execute("update failed_sign_ins set last = last + interval '20 seconds'")


def test_a_person_signs_in(client):
    assert client.get("/reports").status_code == 401
    me = sign_in(client, " Employee ")
    assert (me.status_code, me.json()["username"], me.json()["role"]) == (
        200,
        "employee",
        "Employee",
    )
    assert {r["code"] for r in client.get("/reports").json()} == {"ACME", "KO"}
    client.post("/logout")
    assert client.get("/reports").status_code == 401


def test_every_refusal_says_the_same(client, owner):  # noqa: F811
    owner.execute("update users set active = false where username = 'manager'")
    refusals = [
        sign_in(client, "employee", "wrong"),
        sign_in(client, "manager"),  # the right password, but switched off
        sign_in(client, "nobody"),
        sign_in(client, "ana@example.com"),
        sign_in(client, "admin"),  # a demo person, who has no password
    ]
    assert {(r.status_code, r.text) for r in refusals} == {
        (403, '{"detail":"The username or password is not right."}')
    }


def test_a_name_that_does_not_exist_also_has_its_password_checked(client, monkeypatch):
    checked = []
    argon = client.app.state.door.hasher.argon
    verify = type(argon).verify
    monkeypatch.setattr(
        type(argon), "verify", lambda self, *given: checked.append(1) or verify(self, *given)
    )
    sign_in(client, "nobody")
    sign_in(client, "employee", "wrong")
    assert len(checked) == 2


def test_guessing_an_account_has_to_wait(client, owner):  # noqa: F811
    for _ in range(REAL.free_tries_per_account):
        assert sign_in(client, password="wrong").status_code == 403
    still_waiting(owner)
    refused = sign_in(client)  # even the right password
    assert refused.status_code == 429
    assert 10 < int(refused.headers["retry-after"]) <= 21
    assert sign_in(client, "ana").status_code == 200  # nobody else has to
    owner.execute("update failed_sign_ins set times = 1000, last = clock_timestamp()")
    assert int(sign_in(client).headers["retry-after"]) > REAL.longest_wait_seconds - 20
    owner.execute("update failed_sign_ins set last = now() - interval '6 minutes'")
    assert sign_in(client).status_code == 200
    assert owner.execute("select from failed_sign_ins").fetchall() == []


def test_a_name_that_does_not_exist_waits_too(client, owner):  # noqa: F811
    codes = [sign_in(client, "nobody").status_code for _ in range(5)]
    still_waiting(owner)
    assert [*codes, sign_in(client, "nobody").status_code] == [403] * 5 + [429]


def test_a_stranger_cannot_shut_somebody_out(client, owner):  # noqa: F811
    use(client, WITH_SECRETS.model_copy(update={"logins_per_minute": 100}))
    assert sign_in(client).status_code == 200
    client.post("/logout", headers={"x-page-secret": "p" * 32})
    own_browser = client.cookies["session"]
    client.cookies.clear()
    for _ in range(5):
        sign_in(client, password="wrong", address="198.51.100.7")
    still_waiting(owner)
    assert sign_in(client).status_code == 429
    client.cookies.set("session", own_browser)
    assert sign_in(client).status_code == 200


def test_guessing_many_accounts_from_one_address_has_to_wait(client, owner):  # noqa: F811
    use(client, WITH_SECRETS.model_copy(update={"free_tries_per_address": 3}))
    codes = [sign_in(client, f"person{number}").status_code for number in range(3)]
    still_waiting(owner)
    assert [*codes, sign_in(client).status_code] == [403, 403, 403, 429]
    # Signing in to an account of one's own does not start the count again.
    assert sign_in(client, address="198.51.100.7").status_code == 200


def test_tries_are_kept_scrambled(client, owner):  # noqa: F811
    sign_in(client, "my secret typed here")
    [who] = owner.execute("select who from failed_sign_ins").fetchone()
    assert "secret" not in who


def test_a_password_change_ends_every_other_login(client):
    sign_in(client)
    stolen = client.cookies["session"]
    wrong = client.post("/password", json={"old": "wrong", "new": NEW})
    assert wrong.status_code == 403
    assert client.post("/password", json={"old": GOOD, "new": "short"}).status_code == 400
    assert client.post("/password", json={"old": GOOD, "new": GOOD}).status_code == 400
    assert client.post("/password", json={"old": GOOD, "new": NEW}).status_code == 204
    assert client.get("/reports").status_code == 200  # this browser stays signed in
    client.cookies.clear()
    client.cookies.set("session", stolen)
    assert client.get("/reports").status_code == 401
    assert sign_in(client).status_code == 403
    assert sign_in(client, password=NEW).status_code == 200


def test_a_temporary_password_only_lets_you_choose_your_own(client, owner):  # noqa: F811
    [user_id] = owner.execute("select id from users where username = 'employee'").fetchone()
    set_password(owner, user_id, Hasher(REAL).hash("temporary-one"), is_temporary=True)
    assert sign_in(client, password="temporary-one").json()["must_change_password"] is True
    assert client.get("/reports").status_code == 403
    assert client.post("/password", json={"old": "temporary-one", "new": NEW}).status_code == 204
    assert client.get("/reports").status_code == 200

    set_password(owner, user_id, Hasher(REAL).hash("temporary-two"), is_temporary=True)
    owner.execute("update passwords set set_at = now() - interval '4 days'")
    assert "has ended" in sign_in(client, password="temporary-two").json()["detail"]


def test_a_password_is_saved_again_when_the_settings_go_up(client, owner):  # noqa: F811
    saved = "select hash, session_version from passwords join users on id = user_id where username = 'employee'"
    before = owner.execute(saved).fetchone()
    sign_in(client)
    after = owner.execute(saved).fetchone()
    assert ("m=64," in before[0], "m=128," in after[0]) == (True, True)
    assert before[1] == after[1]  # nobody has to sign in again for that
    assert sign_in(client).status_code == 200


def test_the_role_picker_is_off_unless_asked_for(client):
    assert Settings(_env_file=None).demo_login is False
    assert client.get("/demo-accounts").status_code == 404
    assert client.post("/login", json={"username": "admin"}).status_code == 404
    use(client, SETTINGS)  # and stays off when real people use the database
    assert client.post("/login", json={"username": "admin"}).status_code == 404
    assert sign_in(client).status_code == 200


def test_a_cookie_from_the_demo_is_worth_nothing_here(client, owner):  # noqa: F811
    owner.execute("delete from passwords")
    use(client, SETTINGS)
    assert sign_in(client).status_code == 404
    assert client.post("/login", json={"username": "admin"}).status_code == 200
    assert client.get("/reports").status_code == 200
    use(client, REAL)
    assert client.get("/reports").status_code == 401


def test_no_password_is_logged(client, caplog):
    caplog.set_level(logging.DEBUG)
    sign_in(client)
    sign_in(client, password="wrong but private")
    client.post("/password", json={"old": GOOD, "new": NEW})
    client.post("/password", json={"old": GOOD, "new": ["wrong but private"]})
    assert "employee signed in" in caplog.text
    assert not any(secret in caplog.text for secret in (GOOD, NEW, "private", "$argon2"))


def test_only_the_person_signed_in_can_replace_a_password(client):
    with client.app.state.pool.connection() as connection:
        saved = connection.execute("select hash from saved_password('ana')").fetchone()["hash"]
        connection.execute("select replace_password(%s, 'x', true)", [saved])  # nobody is signed in
        assert (
            connection.execute("select hash from saved_password('ana')").fetchone()["hash"] == saved
        )
