"""The people of an office: their passwords, role and groups.

Make the first admin, from the backend folder. It asks for the password without showing it. From then
on the role picker of the demo is off:
  uv run python -m app.people USERNAME

The same command gives an admin who forgot theirs a new password. Everyone else asks an admin.
"""

import re
import sys
import unicodedata
from getpass import getpass

import psycopg

from app.config import Settings, get_settings
from app.database import StoreError, clear_errors
from app.load import DEMO, add_office
from app.migrate import migrate
from app.passwords import BadPassword, Hasher, check_new

USERNAME = re.compile(r"[\w.-]{2,40}")


class BadChange(Exception):
    """Why a person was not added or changed, for the admin."""


def tidy_username(typed: str) -> str:
    """The one way a username is written, so that Ana and ana are the same person."""
    username = unicodedata.normalize("NFKC", typed).strip().casefold()
    if not USERNAME.fullmatch(username):
        raise BadChange(
            "A username has 2 to 40 letters, digits, dots, dashes or underscores. It is not an email."
        )
    return username


def set_password(
    connection: psycopg.Connection, user_id: int, hashed: str, is_temporary: bool = False
) -> None:
    """Every cookie the person had stops working."""
    connection.execute(
        "insert into passwords (user_id, hash) values (%s, %s) "
        "on conflict (user_id) do update set hash = excluded.hash, set_at = now()",
        [user_id, hashed],
    )
    connection.execute(
        "update users set must_change_password = %s, session_version = session_version + 1 "
        "where id = %s",
        [is_temporary, user_id],
    )


def make_admin(
    connection: psycopg.Connection, settings: Settings, username: str, password: str
) -> str:
    """Add this person, or change them, so that they can sign in and manage people."""
    username = tidy_username(username)
    check_new(password, username, settings.password_least_characters)
    hashed = Hasher(settings).hash(password)
    with connection.transaction():
        if not connection.execute("select 1 from offices").fetchone():
            add_office(connection, [DEMO["shared_with"]])
        # ponytail: the first office, because there is one. Name it here when there are several.
        [user_id, office_id] = connection.execute(
            "insert into users (office_id, username, role) "
            "select (select min(id) from offices), %s, min(name) from roles where may_manage_people "
            "on conflict (username) do update set role = excluded.role, active = true "
            "returning id, office_id",
            [username],
        ).fetchone()
        connection.execute(
            "insert into user_groups select %s, id from groups where office_id = %s "
            "on conflict do nothing",
            [user_id, office_id],
        )
        set_password(connection, user_id, hashed)
    return username


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: uv run python -m app.people <username>")
        return 1
    settings = get_settings()
    try:
        tidy_username(sys.argv[1])
        password = getpass("Password: ")
        if getpass("The same again: ") != password:
            raise BadPassword("The two are not the same.")
        owner = settings.database_owner_url.get_secret_value()
        with clear_errors(), psycopg.connect(owner, connect_timeout=5) as connection:
            migrate(connection)
            username = make_admin(connection, settings, sys.argv[1], password)
    except (StoreError, BadChange, BadPassword) as error:
        print(f"Error: {error}")
        return 1
    print(f"{username} is an admin, in every group, and can sign in.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
