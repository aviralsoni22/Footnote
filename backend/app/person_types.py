"""Types of people, such as Finance analyst: made, changed and deleted by an admin.

A type has a role (what its people may do) and groups (what they may read).
"""

import psycopg

from app.people import (
    DEMO_ADMIN,
    MOST_NAME_CHARACTERS,
    BadChange,
    is_demo_person,
    note,
    office_of,
)


def save_type(
    connection: psycopg.Connection,
    admin: str,
    type_id: int | None,
    name: str,
    role: str,
    groups: list[str],
) -> None:
    """Add a type, or change one. A change counts for everyone who has it, from their next click.

    An admin may rename their own type, but not change what it gives: that would be their own access.
    """
    name = " ".join(name.split())
    if not 1 <= len(name) <= MOST_NAME_CHARACTERS:
        raise BadChange(f"The name of a type has 1 to {MOST_NAME_CHARACTERS} characters.")
    with connection.transaction():
        office_id = office_of(connection, admin)
        if connection.execute(
            "select 1 from types where office_id = %s and lower(name) = lower(%s) "
            "and id is distinct from %s",
            [office_id, name, type_id],
        ).fetchone():
            raise BadChange(f"There is already a type called {name}.")
        if not connection.execute("select 1 from roles where name = %s", [role]).fetchone():
            raise BadChange(f"There is no role called {role}.")
        old_name = old_access = ""
        is_own = False
        if type_id is None:
            [type_id] = connection.execute(
                "insert into types (office_id, name, role) values (%s, %s, %s) returning id",
                [office_id, name, role],
            ).fetchone()
        else:
            old_name, old_access = describe_type(connection, office_id, type_id)
            protected = [admin] + [DEMO_ADMIN] * is_demo_person(connection, admin)
            is_own = connection.execute(
                "select 1 from users where username = any(%s) and type_id = %s",
                [protected, type_id],
            ).fetchone()
            connection.execute(
                "update types set name = %s, role = %s where id = %s", [name, role, type_id]
            )
            connection.execute("delete from type_groups where type_id = %s", [type_id])
        added = connection.execute(
            "insert into type_groups select %s, id from groups "
            "where office_id = %s and name = any(%s)",
            [type_id, office_id, groups],
        ).rowcount
        if added != len(set(groups)):
            raise BadChange(
                "One of the groups does not exist any more. Please open the page again."
            )
        [name, access] = describe_type(connection, office_id, type_id)
        if is_own and access != old_access:
            raise BadChange(
                "This is your own type, or the demo's Admin has it. You cannot change what it gives."
            )
        if (name, access) != (old_name, old_access):
            before = f"{old_name}: {old_access}" if old_name else ""
            what = f"type {old_name or name}"
            note(connection, office_id, admin, what, before, f"{name}: {access}")


def delete_type(connection: psycopg.Connection, admin: str, type_id: int) -> None:
    with connection.transaction():
        office_id = office_of(connection, admin)
        [name, access] = describe_type(connection, office_id, type_id)
        people = connection.execute(
            "select username from users where type_id = %s order by username", [type_id]
        ).fetchall()
        if people:
            names = ", ".join(username for [username] in people)
            raise BadChange(f"These people still have this type: {names}. Give them another first.")
        connection.execute("delete from types where id = %s", [type_id])
        note(connection, office_id, admin, f"type {name}", f"{name}: {access}", "")


def describe_type(connection: psycopg.Connection, office_id: int, type_id: int) -> tuple[str, str]:
    """Its name, and what it gives in words for the record of changes."""
    row = connection.execute(
        "select name, role, array(select groups.name from groups join type_groups "
        "    on group_id = groups.id where type_id = types.id order by groups.name) "
        "from types where office_id = %s and id = %s",
        [office_id, type_id],
    ).fetchone()
    if not row:
        raise BadChange("This type does not exist any more. Please open the page again.")
    [name, role, groups] = row
    return name, f"{role}, reads {', '.join(groups) or 'nothing'}"
