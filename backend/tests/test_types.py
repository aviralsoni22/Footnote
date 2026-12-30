"""Types give access: the move from a role and groups for each person, against a real Postgres."""

import shutil

from app.migrate import MIGRATIONS, migrate
from tests.test_database import database, owner  # noqa: F401, they are fixtures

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
