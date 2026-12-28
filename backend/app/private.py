"""Private pages: which group may read each passage of a report.

A passage starts with its report's group. A manager can give pages a narrower one. Postgres enforces
it (see migrations/004_private_pages.sql), and the code here only changes it, as the owner of the tables.
"""

import re

import psycopg

from app.chunks import INHERITED
from app.database import NotAllowed
from app.search import plain_words


def act_as(connection: psycopg.Connection, user_id: int) -> None:
    """For the rest of this transaction, visible_reports() and my_group_ids() mean this person's."""
    connection.execute("select set_config('app.user_id', %s, true)", [str(user_id)])


def mark_pages(
    connection: psycopg.Connection, user_id: int, report_id: int, first: int, last: int, group: str
) -> None:
    """Let only this group read these pages. The report's own group opens them again.

    Pages this person may not read are left as they are, and they are not told about them.
    """
    with connection.transaction():
        act_as(connection, user_id)
        report = connection.execute(
            "select office_id, code from reports where id = %s and state = 'Ready' "
            "and id in (select visible_reports()) for update",
            [report_id],
        ).fetchone()
        if not report:
            raise NotAllowed("There is no such report.")
        mine = connection.execute(
            "select id from groups where name = %s and id in (select my_group_ids())", [group]
        ).fetchone()
        if not mine:
            raise NotAllowed(f"You are not in a group called {group}.")
        check_narrower(connection, groups_of(connection, report_id), group)
        marked = connection.execute(
            "update passages set group_id = %s where report_id = %s and page_index between %s and %s "
            "and group_id in (select my_group_ids())",
            [mine[0], report_id, first, last],
        )
        if not marked.rowcount:
            raise NotAllowed("There are no such pages.")
        if page := repeats_private_headings(connection, report_id):
            raise NotAllowed(
                f"The table on {page} goes on from a private page and repeats its headings, so both "
                "pages need the same group. Nothing was changed."
            )
        connection.execute("update reports set note = null where id = %s", [report_id])
        label_names(connection, *report)


def groups_of(connection: psycopg.Connection, report_id: int) -> list[str]:
    return connection.execute("select groups_of(%s)", [report_id]).fetchone()[0]


def check_narrower(connection: psycopg.Connection, wide: list[str], narrow: str) -> None:
    """Refuse a group that would keep nobody out, so that nothing looks private when it is not."""
    kept_out = connection.execute(
        "select from narrower_groups() where wide = any(%s) and narrow = %s", [wide, narrow]
    ).fetchone()
    if narrow not in wide and kept_out is None:
        raise NotAllowed(
            f"Everyone who sees this report is in {narrow} too, so nobody is kept out."
        )


def repeats_private_headings(connection: psycopg.Connection, report_id: int) -> str:
    """An open page whose first table took its headings from a private page before it, or ""."""
    row = connection.execute(
        "select page.printed_page, page.page_index from passages as page "
        "join passages as before on before.report_id = page.report_id "
        "    and before.page_index = page.page_index - 1 and before.group_id <> page.group_id "
        "where page.id in (select min(id) from passages where report_id = %s and kind = 'table' "
        "                  group by page_index) "
        "and position(%s in page.text) > 0 "
        "and page.group_id in (select group_id from report_groups where report_id = page.report_id) "
        "and before.group_id in (select my_group_ids()) order by page.page_index limit 1",
        [report_id, INHERITED],
    ).fetchone()
    return (f"page {row[0]}" if row[0] else f"sheet {row[1]}") if row else ""


def label_names(connection: psycopg.Connection, office_id: int, code: str) -> None:
    """Give each other name of a subject the group of a passage that prints it, an open one if any."""
    names = connection.execute(
        "select name from names where (office_id, code) = (%s, %s)", [office_id, code]
    ).fetchall()
    if not names:
        return
    passages = connection.execute(
        "select text, passages.group_id from passages "
        "join reports on reports.id = passages.report_id "
        "join report_groups on report_groups.report_id = reports.id "
        "where (office_id, code) = (%s, %s) "
        "order by passages.group_id <> report_groups.group_id, passages.id",  # false first
        [office_id, code],
    ).fetchall()
    texts = [(plain_words(text), group_id) for text, group_id in passages]
    for [name] in names:
        printed = (group for text, group in texts if re.search(rf"\b{re.escape(name)}\b", text))
        group = next(printed, None)
        if group:
            connection.execute(
                "update names set group_id = %s where (office_id, name) = (%s, %s)",
                [group, office_id, name],
            )
        else:  # no passage prints it any more, so nobody can say who may know it
            connection.execute(
                "delete from names where (office_id, name) = (%s, %s)", [office_id, name]
            )
