"""The people of an office, against a real Postgres."""

import psycopg
import pytest

from app import people
from app.database import Library, NotAllowed
from app.passwords import Hasher
from app.people import BadChange, make_admin, tidy_username
from tests.test_database import database, owner, pool  # noqa: F401, they are fixtures
from tests.test_passwords import FAST, GOOD


def test_usernames_are_written_in_one_way():
    assert tidy_username(" Ana.Lee ") == "ana.lee"
    for bad in ("ana@example.com", "a", "ana lee", "x" * 41, "ana\nlee"):
        with pytest.raises(BadChange):
            tidy_username(bad)


def test_the_first_admin(owner, pool):  # noqa: F811
    assert make_admin(owner, FAST, "Ana", GOOD) == "ana"
    ana = Library(pool, "ana", FAST)
    assert (ana.role, ana.groups()) == ("Admin", ["Everyone", "Finance", "Leadership"])
    [saved] = owner.execute(
        "select hash from passwords join users on id = user_id where not is_dummy"
    ).fetchone()
    assert GOOD not in saved and Hasher(FAST).matches(saved, GOOD)
    make_admin(owner, FAST, "ana", "eight brown horses run")  # she forgot it
    assert owner.execute("select has_passwords()").fetchone() == (True,)


def test_the_first_admin_of_an_empty_database(owner):  # noqa: F811
    owner.execute("truncate offices, roles restart identity cascade")
    make_admin(owner, FAST, "ana", GOOD)
    assert owner.execute("select username from users").fetchall() == [("ana",)]
    assert owner.execute("select name from groups").fetchall() == [("Everyone",)]


def test_the_command_asks_for_the_password(owner, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(people, "get_settings", lambda: FAST)
    monkeypatch.setattr(people.sys, "argv", ["people", "ana"])
    typed = iter([GOOD, "something else", GOOD, GOOD])
    monkeypatch.setattr(people, "getpass", lambda prompt: next(typed))
    assert people.main() == 1
    assert people.main() == 0
    assert GOOD not in capsys.readouterr().out


def test_the_app_cannot_read_passwords(owner, pool):  # noqa: F811
    make_admin(owner, FAST, "ana", GOOD)
    with pool.connection() as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("select from passwords")


def test_a_person_switched_off_sees_nothing_more(owner, pool):  # noqa: F811
    manager = Library(pool, "manager", FAST)
    assert manager.reports()
    owner.execute("update users set active = false where username = 'manager'")
    assert (manager.reports(), manager.groups()) == ([], [])  # an answer was still being written
    with pytest.raises(NotAllowed):
        Library(pool, "manager", FAST)
