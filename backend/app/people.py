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
from app.database import NotAllowed, StoreError, clear_errors
from app.load import DEMO, add_office
from app.migrate import migrate
from app.passwords import BadPassword, Hasher, check_new, make_temporary

USERNAME = re.compile(r"[\w.-]{2,40}")
MOST_GROUP_CHARACTERS = 40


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


def office_of(connection: psycopg.Connection, admin: str) -> int:
    """The admin's office. Changes to its people then take turns, so that two admins cannot switch each
    other off at the same moment."""
    row = connection.execute(
        "select offices.id from users join roles on roles.name = role "
        "join offices on offices.id = office_id "
        "where username = %s and active and may_manage_people for update of offices",
        [admin],
    ).fetchone()
    if not row:
        raise NotAllowed(f"{admin} may not manage people.")
    return row[0]


def list_people(connection: psycopg.Connection, admin: str) -> dict:
    """Everyone in the office, and the roles and groups to choose from."""
    with connection.transaction():
        office_id = office_of(connection, admin)
        people = connection.execute(
            "select username, role, active, user_id is not null, must_change_password, array("
            "    select name from groups join user_groups on group_id = groups.id "
            "    where user_groups.user_id = users.id order by name) "
            "from users left join passwords on user_id = users.id "
            "where office_id = %s order by not active, username",
            [office_id],
        ).fetchall()
        groups = connection.execute(
            "select name from groups where office_id = %s order by name", [office_id]
        ).fetchall()
        roles = connection.execute("select name from roles order by name").fetchall()
    fields = ("username", "role", "active", "has_password", "must_change_password", "groups")
    return {
        "people": [dict(zip(fields, person, strict=True)) for person in people],
        "roles": [name for [name] in roles],
        "groups": [name for [name] in groups],
    }


def add_person(
    connection: psycopg.Connection,
    hasher: Hasher,
    admin: str,
    username: str,
    role: str,
    groups: list[str],
) -> dict:
    """Returns the username and a temporary password, which is shown once and never kept."""
    username, password = tidy_username(username), make_temporary()
    hashed = hasher.hash(password)
    with connection.transaction():
        office_id = office_of(connection, admin)
        check_role(connection, role)
        row = connection.execute(
            "insert into users (office_id, username, role) values (%s, %s, %s) "
            "on conflict do nothing returning id",
            [office_id, username, role],
        ).fetchone()
        if not row:
            raise BadChange(f"There is already somebody called {username}.")
        put_in_groups(connection, office_id, row[0], groups)
        set_password(connection, row[0], hashed, is_temporary=True)
    return {"username": username, "temporary_password": password}


def change_person(
    connection: psycopg.Connection,
    admin: str,
    username: str,
    role: str,
    groups: list[str],
    active: bool,
) -> None:
    """The person has to sign in again. One admin who can sign in must always be left."""
    with connection.transaction():
        office_id = office_of(connection, admin)
        check_role(connection, role)
        user_id = person_called(connection, office_id, username)
        connection.execute(
            "update users set role = %s, active = %s, session_version = session_version + 1 "
            "where id = %s",
            [role, active, user_id],
        )
        put_in_groups(connection, office_id, user_id, groups)
        left = connection.execute(
            "select 1 from users join roles on roles.name = role join passwords on user_id = users.id "
            "where office_id = %s and active and may_manage_people",
            [office_id],
        ).fetchone()
        if not left:
            raise BadChange("This is the last admin. Make somebody else an admin first.")


def reset_password(
    connection: psycopg.Connection, hasher: Hasher, admin: str, username: str
) -> dict:
    """For somebody who forgot theirs."""
    if username == admin:
        raise BadChange("Change your own password with the old one.")
    password = make_temporary()
    hashed = hasher.hash(password)
    with connection.transaction():
        user_id = person_called(connection, office_of(connection, admin), username)
        set_password(connection, user_id, hashed, is_temporary=True)
    return {"username": username, "temporary_password": password}


def add_group(connection: psycopg.Connection, admin: str, name: str) -> None:
    name = " ".join(name.split())
    if not 1 <= len(name) <= MOST_GROUP_CHARACTERS:
        raise BadChange(f"The name of a group has 1 to {MOST_GROUP_CHARACTERS} characters.")
    with connection.transaction():
        office_id = office_of(connection, admin)
        if connection.execute(
            "select 1 from groups where office_id = %s and lower(name) = lower(%s)",
            [office_id, name],
        ).fetchone():
            raise BadChange(f"There is already a group called {name}.")
        connection.execute(
            "insert into groups (office_id, name) values (%s, %s)", [office_id, name]
        )


def check_role(connection: psycopg.Connection, role: str) -> None:
    if not connection.execute("select 1 from roles where name = %s", [role]).fetchone():
        raise BadChange(f"There is no role called {role}.")


def person_called(connection: psycopg.Connection, office_id: int, username: str) -> int:
    row = connection.execute(
        "select id from users where office_id = %s and username = %s", [office_id, username]
    ).fetchone()
    if not row:
        raise BadChange(f"There is nobody called {username}.")
    return row[0]


def put_in_groups(
    connection: psycopg.Connection, office_id: int, user_id: int, names: list[str]
) -> None:
    """In these groups and no others."""
    connection.execute("delete from user_groups where user_id = %s", [user_id])
    added = connection.execute(
        "insert into user_groups select %s, id from groups where office_id = %s and name = any(%s)",
        [user_id, office_id, names],
    ).rowcount
    if added != len(set(names)):
        raise BadChange("One of the groups does not exist any more. Please open the page again.")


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
