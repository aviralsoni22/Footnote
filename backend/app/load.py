"""Fill the database from the saved index. Free: nothing is embedded again.

From the backend folder:
  uv run python -m app.load           add or replace every report
  uv run python -m app.load CODE      only the reports with this code
  uv run python -m app.load --fresh   delete everything in the database first, people and private marks included
"""

import json
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import numpy as np
import psycopg

from app.config import Settings, get_settings
from app.database import StoreError, clear_errors, shorten, vector_text
from app.migrate import migrate
from app.numbers import decimal_mark
from app.passwords import Hasher, set_password
from app.private import groups_for, label_names
from app.search import read_index, words

DEMO = json.loads(Path(__file__).with_name("demo.json").read_text(encoding="utf-8"))


# Not the vector add-on: on a hosted database we may not be allowed to put that back.
DELETE_EVERYTHING = """
do $$ declare ours text; begin
    for ours in select format('drop table if exists %s cascade', oid::regclass) from pg_class
        where relnamespace = 'public'::regnamespace and relkind = 'r'
    loop execute ours; end loop;
    for ours in select format('drop function if exists %s cascade', oid::regprocedure) from pg_proc
        where pronamespace = 'public'::regnamespace and not exists
            (select from pg_depend where objid = pg_proc.oid and deptype = 'e')
    loop execute ours; end loop;
end $$"""


def add_office(connection: psycopg.Connection, groups: Iterable[str]) -> None:
    """The office and roles in demo.json, with these groups and nobody in them."""
    connection.execute("insert into offices (name) values (%s)", [DEMO["office"]])
    cursor = connection.cursor()
    cursor.executemany(
        "insert into roles (name, may_manage_reports, may_manage_people) "
        "values (%(name)s, %(may_manage_reports)s, %(may_manage_people)s)",
        DEMO["roles"],
    )
    cursor.executemany(
        "insert into groups (office_id, name) select id, %s from offices", [[g] for g in groups]
    )


def add_demo_office(connection: psycopg.Connection) -> None:
    """The office, roles, types and people in demo.json. None of the people has a password yet."""
    add_office(connection, dict.fromkeys(g for kind in DEMO["types"] for g in kind["groups"]))
    [office_id] = connection.execute("select id from offices").fetchone()
    set_demo_types(connection, office_id)


def set_demo_types(connection: psycopg.Connection, office_id: int) -> None:
    """The types and people of demo.json are as it says, whatever they were before."""
    for kind in DEMO["types"]:
        [type_id] = connection.execute(
            "insert into types (office_id, name, role) values (%s, %s, %s) "
            "on conflict (office_id, lower(name)) "
            "do update set name = excluded.name, role = excluded.role returning id",
            [office_id, kind["name"], kind["role"]],
        ).fetchone()
        connection.execute("delete from type_groups where type_id = %s", [type_id])
        connection.execute(
            "insert into type_groups select %s, id from groups where office_id = %s and name = any(%s)",
            [type_id, office_id, kind["groups"]],
        )
        for person in DEMO["people"]:
            if person["type"] == kind["name"]:
                connection.execute(
                    "insert into users (office_id, username, type_id) values (%s, %s, %s) "
                    "on conflict (username) do update set type_id = excluded.type_id, active = true",
                    [office_id, person["username"], type_id],
                )


def add_demo_passwords(connection: psycopg.Connection, settings: Settings) -> None:
    """Let the demo's people sign in with the passwords in demo.json, which everyone can read.

    Never without DEMO_LOGIN, and never where a real person has a password.
    """
    if not settings.demo_login or connection.execute("select has_passwords()").fetchone()[0]:
        return
    without = dict(
        connection.execute(
            "select username, id from users where id not in (select user_id from passwords)"
        ).fetchall()
    )
    for person in DEMO["people"]:
        if person["username"] in without:
            hashed = Hasher(settings).hash(person["password"])
            set_password(connection, without[person["username"]], hashed, is_dummy=True)


def start_report(connection: psycopg.Connection, office_id: int, file_name: str) -> int:
    return connection.execute(
        "insert into reports (office_id, file_name, state) values (%s, %s, 'Loading') returning id",
        [office_id, file_name],
    ).fetchone()[0]


def group_called(connection: psycopg.Connection, office_id: int, name: str) -> int:
    row = connection.execute(
        "select id from groups where (office_id, name) = (%s, %s)", [office_id, name]
    ).fetchone()
    if not row:
        raise StoreError(f"There is no group called {name}.")
    return row[0]


def load_report(
    connection: psycopg.Connection,
    settings: Settings,
    chunks: list[dict],
    vectors: np.ndarray,
    owners: list[int],
    group: str = DEMO["shared_with"],
    office: str = DEMO["office"],
    report_id: int | None = None,
    readers: str | None = None,
) -> int:
    """Add one report, or replace it if it is already there. Returns its id.

    An upload already has a row, `report_id`, which said Loading until now. `readers` is the group
    that may read it until its pages are marked, if that is not the report's `group`.

    All or nothing: until the new one is complete, people keep getting the old one.
    `vectors` and `owners` are as in SearchIndex, for this report's chunks.
    """
    about = chunks[0]
    with connection.transaction():
        [office_id] = connection.execute(
            "select id from offices where name = %s", [office]
        ).fetchone()
        [group_id, readers_id] = (
            group_called(connection, office_id, name) for name in (group, readers or group)
        )
        loaded = connection.execute(
            "select id from reports where (office_id, code, period, report_type) = (%s, %s, %s, %s) "
            "for update",  # nobody can mark its pages from here on
            [office_id, about["code"], about["period"], about["report_type"]],
        ).fetchone()
        loaded_id = loaded and loaded[0]
        passage_groups, note = groups_for(connection, loaded_id, chunks, group_id, readers_id)
        connection.execute("delete from reports where id = %s", [loaded_id])
        report_id = report_id or start_report(connection, office_id, "saved index")
        connection.execute(
            "update reports set state = 'Ready', note = %s, subject = %s, code = %s, "
            "year = %s, period = %s, report_type = %s, decimal_mark = %s, embedding_model = %s "
            "where id = %s",
            [
                note,
                about["subject"],
                about["code"],
                about["year"],
                about["period"],
                about["report_type"],
                decimal_mark(c["text"] for c in chunks if c["kind"] != "chart"),
                settings.embedding_model,
                report_id,
            ],
        )
        connection.execute(
            "insert into report_groups values (%s, %s) on conflict do nothing",
            [report_id, group_id],
        )

        for example in DEMO["examples"]:
            if (example["code"], example["period"]) == (about["code"], about["period"]):
                connection.execute(
                    "insert into examples values (%s, %s, %s, %s)",
                    [report_id, example["title"], example["question"], example["several_steps"]],
                )

        counts = [Counter(words(chunk["text"])) for chunk in chunks]
        passage_ids = [
            connection.execute(
                "insert into passages (report_id, label, kind, section, statement, page_index, "
                "printed_page, place, word_count, text, group_id) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "returning id",
                [
                    report_id,
                    chunk["id"],
                    chunk["kind"],
                    chunk["section"],
                    chunk["statement"],
                    chunk["page_index"],
                    chunk["printed_page"],
                    chunk.get("place"),  # a saved index can be older than this
                    count.total(),
                    chunk["text"],
                    passage_group,
                ],
            ).fetchone()[0]
            for chunk, count, passage_group in zip(chunks, counts, passage_groups, strict=True)
        ]
        cursor = connection.cursor()
        with cursor.copy(
            "copy words (report_id, word, passage_id, times, group_id) from stdin"
        ) as copy:
            for passage_id, count, passage_group in zip(
                passage_ids, counts, passage_groups, strict=True
            ):
                for word, times in count.items():
                    copy.write_row((report_id, word, passage_id, times, passage_group))
        pieces = Counter()
        with cursor.copy(
            "copy vectors (passage_id, piece, report_id, group_id, embedding) from stdin"
        ) as copy:
            for vector, number in zip(shorten(vectors), owners, strict=True):
                own = (passage_ids[number], pieces[number], report_id, passage_groups[number])
                copy.write_row((*own, vector_text(vector)))
                pieces[number] += 1
        label_names(connection, office_id, about["code"])
    return report_id


def load(connection, settings, codes: set[str] = frozenset(), fresh: bool = False) -> int:
    """Returns how many reports the database holds."""
    chunks, vectors, owners = read_index(settings=settings)
    unknown = codes - {chunk["code"] for chunk in chunks}
    if unknown:
        raise StoreError(f"Not in the saved index: {', '.join(sorted(unknown))}")
    if fresh:
        connection.execute(DELETE_EVERYTHING)
    migrate(connection)
    if not connection.execute("select 1 from offices").fetchone():
        add_demo_office(connection)
    add_demo_passwords(connection, settings)
    kinds = [(c["code"], c["period"], c["report_type"]) for c in chunks]
    for kind in dict.fromkeys(kinds):
        code, period, report_type = kind
        if codes and code not in codes:
            continue
        numbers = [number for number, other in enumerate(kinds) if other == kind]
        rows = np.isin(owners, numbers)
        own_numbers = np.searchsorted(numbers, owners[rows])  # counted within this report
        own_chunks = [chunks[n] for n in numbers]
        load_report(connection, settings, own_chunks, vectors[rows], own_numbers.tolist())
        print(f"{code} {period} {report_type}: {len(numbers)} passages")
    return connection.execute("select count(*) from reports").fetchone()[0]


def main() -> int:
    names = set(sys.argv[1:])
    settings = get_settings()
    owner = settings.database_owner_url.get_secret_value()
    try:
        # One transaction: if anything fails, the database stays as it was.
        with clear_errors(), psycopg.connect(owner, connect_timeout=5) as connection:
            total = load(connection, settings, names - {"--fresh"}, "--fresh" in names)
        with psycopg.connect(owner, autocommit=True) as connection:
            connection.execute("vacuum analyze")
    except (StoreError, FileNotFoundError) as error:
        print(f"Error: {error}")
        return 1
    print(f"The database holds {total} reports.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
