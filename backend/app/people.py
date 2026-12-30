"""The people of an office: their passwords and their type, which has a role and groups.

Make the first admin, from the backend folder. It asks for the password without showing it. From then
on the accounts of the demo are off:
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
from app.passwords import BadPassword, Hasher, check_new, make_temporary, set_password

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


def office_of(connection: psycopg.Connection, admin: str) -> int:
    """The admin's office. Changes to its people then take turns, so that two admins cannot switch each
    other off at the same moment."""
    connection.execute(
        "select from offices where id = (select office_id from users where username = %s) for update",
        [admin],
    )
    # Asked only now, because the one before may have taken this admin's rights away.
    row = connection.execute(
        "select users.office_id from users join types on types.id = type_id "
        "join roles on roles.name = role where username = %s and active and may_manage_people",
        [admin],
    ).fetchone()
    if not row:
        raise NotAllowed(f"{admin} may not manage people.")
    return row[0]


def list_people(connection: psycopg.Connection, admin: str) -> dict:
    """Everyone in the office, and the types to choose from."""
    with connection.transaction():
        office_id = office_of(connection, admin)
        people = connection.execute(
            "select username, types.name, active, "
            "user_id is not null and not (is_dummy and has_passwords()), must_change_password "
            "from users join types on types.id = type_id left join passwords on user_id = users.id "
            "where users.office_id = %s order by not active, username",
            [office_id],
        ).fetchall()
        types = connection.execute(
            "select name, role, array(select groups.name from groups join type_groups "
            "    on group_id = groups.id where type_id = types.id order by groups.name) "
            "from types where office_id = %s order by name",
            [office_id],
        ).fetchall()
    fields = ("username", "type", "active", "has_password", "must_change_password")
    return {
        "people": [dict(zip(fields, person, strict=True)) for person in people],
        "types": [dict(zip(("name", "role", "groups"), kind, strict=True)) for kind in types],
    }


def add_person(
    connection: psycopg.Connection, hasher: Hasher, admin: str, username: str, kind: str
) -> dict:
    """Returns the username and a temporary password, which is shown once and never kept."""
    username, password = tidy_username(username), make_temporary()
    hashed = hasher.hash(password)
    with connection.transaction():
        office_id = office_of(connection, admin)
        row = connection.execute(
            "insert into users (office_id, username, type_id) values (%s, %s, %s) "
            "on conflict do nothing returning id",
            [office_id, username, type_called(connection, office_id, kind)],
        ).fetchone()
        if not row:
            raise BadChange(f"There is already somebody called {username}.")
        set_password(connection, row[0], hashed, is_temporary=True)
    return {"username": username, "temporary_password": password}


def change_person(
    connection: psycopg.Connection, admin: str, username: str, kind: str, active: bool
) -> None:
    """Counts from the person's next click. Someone who is switched off is also signed out."""
    with connection.transaction():
        office_id = office_of(connection, admin)
        user_id = person_called(connection, office_id, username)
        connection.execute(
            "update users set type_id = %s, active = %s, "
            "session_version = session_version + (not %s)::int where id = %s",
            [type_called(connection, office_id, kind), active, active, user_id],
        )
        check_admin_left(connection, office_id)


def check_admin_left(connection: psycopg.Connection, office_id: int) -> None:
    """One admin who can sign in must always be left."""
    if not connection.execute(
        "select 1 from users join types on types.id = type_id join roles on roles.name = role "
        "join passwords on user_id = users.id "
        "where users.office_id = %s and active and may_manage_people and not is_dummy",
        [office_id],
    ).fetchone():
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


def type_called(connection: psycopg.Connection, office_id: int, name: str) -> int:
    row = connection.execute(
        "select id from types where office_id = %s and name = %s", [office_id, name]
    ).fetchone()
    if not row:
        raise BadChange(f"There is no type called {name} any more. Please open the page again.")
    return row[0]


def person_called(connection: psycopg.Connection, office_id: int, username: str) -> int:
    row = connection.execute(
        "select id from users where office_id = %s and username = %s", [office_id, username]
    ).fetchone()
    if not row:
        raise BadChange(f"There is nobody called {username}.")
    return row[0]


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
            # Named like their role. An admin adds others.
            connection.execute(
                "insert into types (office_id, name, role) "
                "select offices.id, roles.name, roles.name from offices, roles"
            )
            connection.execute(
                "insert into type_groups select types.id, groups.id from types, groups"
            )
        # ponytail: the first office, because there is one. Name it here when there are several.
        [office_id, type_id] = connection.execute(
            "select office_id, types.id from types join roles on roles.name = role "
            "left join type_groups on type_id = types.id where may_manage_people "
            "group by types.id order by office_id, count(group_id) desc, types.id limit 1"
        ).fetchone()
        [user_id] = connection.execute(
            "insert into users (office_id, username, type_id) values (%s, %s, %s) "
            "on conflict (username) do update set type_id = excluded.type_id, active = true "
            "returning id",
            [office_id, username, type_id],
        ).fetchone()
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
    print(f"{username} is an admin and can sign in.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
