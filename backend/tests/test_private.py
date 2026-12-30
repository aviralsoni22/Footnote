"""Private pages, against a real Postgres. Models are stand-ins."""

import json

import numpy as np
import pytest

from app import server, upload
from app.chunks import INHERITED
from app.database import Library, StoreError
from app.llm import Reply
from app.private import mark_pages
from app.tools import Tools
from tests.test_database import (  # noqa: F401, some are fixtures
    BUDGET,
    SETTINGS,
    VECTORS,
    choose,
    chunk,
    database,
    owner,
    pool,
)
from tests.test_database import add as load
from tests.test_server import ask, client, log_in, report_ids  # noqa: F401
from tests.test_upload import SAMPLES, add

TABLES = ("passages", "vectors", "words")
SECRET = "Layoffs of 4321 people are planned"


def page(number, text, code="BUDG", statement=None):
    made = chunk(code, "Department budget", 1, text, statement=statement)
    return made | {"page_index": number, "id": f"{code}-2026-{number}-1"}


OPEN, HIDDEN, LAST = page(1, BUDGET[0]["text"]), page(2, SECRET), page(3, "Travel is 12 thousand")
FILE = [OPEN, HIDDEN, LAST]


def person(owner, username):  # noqa: F811
    return owner.execute("select id from users where username = %s", [username]).fetchone()[0]


def mark(owner, username, report_id, first, last, group):  # noqa: F811
    mark_pages(owner, person(owner, username), report_id, first, last, group)


@pytest.fixture
def budget(owner):  # noqa: F811
    """Three pages for Finance, the second only for Leadership."""
    report_id = load(owner, FILE, group="Finance")
    mark(owner, "admin", report_id, 2, 2, "Leadership")
    return report_id


def pages_read(pool, username, report_id):  # noqa: F811
    """The pages a person gets from each table with no filter but the report."""
    with Library(pool, username, SETTINGS).connection() as connection:
        found = [
            connection.execute(
                f"select distinct page_index from {table} join passages on passages.id = {key} "
                f"where {table}.report_id = %s",
                [report_id],
            ).fetchall()
            for table, key in (("vectors", "passage_id"), ("words", "passage_id"))
        ]
        found.append(
            connection.execute(
                "select page_index from passages where report_id = %s", [report_id]
            ).fetchall()
        )
    [pages] = {tuple(sorted(row["page_index"] for row in rows)) for rows in found}
    return pages


def rows_seen(pool, username):  # noqa: F811
    with Library(pool, username, SETTINGS).connection() as connection:
        return {
            table: {
                row["group_id"]
                for row in connection.execute(f"select distinct group_id from {table}").fetchall()
            }
            for table in TABLES
        }


def test_with_no_filter_nobody_gets_a_passage_of_another_group(pool, owner, budget):  # noqa: F811
    for username in ("employee", "manager", "admin"):
        own = owner.execute(
            "select array_agg(group_id) from user_groups where user_id = %s",
            [person(owner, username)],
        ).fetchone()[0]
        for groups in rows_seen(pool, username).values():
            assert groups and groups <= set(own)
    # Joins could hide a leak in one table, so count the rows of each on its own too.
    counts = {
        table: owner.execute(
            f"select count(*) from {table} where report_id = %s "
            "and group_id <> (select id from groups where name = 'Leadership')",
            [budget],
        ).fetchone()[0]
        for table in TABLES
    }
    with Library(pool, "manager", SETTINGS).connection() as connection:
        for table, count in counts.items():
            row = connection.execute(
                f"select count(*) as n from {table} where report_id = %s", [budget]
            ).fetchone()
            assert row["n"] == count
    assert pages_read(pool, "employee", budget) == ()
    assert pages_read(pool, "manager", budget) == (1, 3)
    assert pages_read(pool, "admin", budget) == (1, 2, 3)


def test_a_mark_never_opens_a_page_to_people_outside_the_report(pool, owner, budget):  # noqa: F811
    with pytest.raises(StoreError, match="nobody is kept out"):
        mark(owner, "admin", budget, 1, 3, "Everyone")
    assert pages_read(pool, "employee", budget) == ()
    mark(owner, "admin", budget, 1, 3, "Finance")
    assert pages_read(pool, "manager", budget) == (1, 2, 3)


def test_the_label_cannot_be_left_out_or_differ_from_its_copies(owner, budget):  # noqa: F811
    for table in TABLES:
        kinds = owner.execute(
            f"select is_nullable from information_schema.columns "
            f"where table_name = '{table}' and column_name = 'group_id'"
        ).fetchone()
        assert kinds == ("NO",)
    owner.execute("update passages set group_id = 1 where report_id = %s", [budget])
    for table in TABLES:
        groups = owner.execute(
            f"select distinct group_id from {table} where report_id = %s", [budget]
        ).fetchall()
        assert groups == [(1,)]


def test_a_private_page_never_reaches_the_model(client, owner, budget, monkeypatch):  # noqa: F811
    read = []

    def spy(instructions, message, **options):
        read.append(message)
        text = "NOT FOUND: nothing."
        if options:  # the agent
            step = {"tool": "search", "subject": "Department budget", "query": "layoffs planned"}
            text = json.dumps({"tools": [step]} if len(read) % 2 else {"answer": text})
        return Reply(text, "fake", "fake", 9, 9, 0.001, 0.1)

    monkeypatch.setattr(server, "ask_model", spy)
    question = "How many layoffs does the Department budget plan?"
    for username, sees in (("manager", False), ("admin", True)):
        log_in(client, username)
        for several_steps in (False, True):
            read.clear()
            events = ask(client, [budget], question, several_steps=several_steps)
            assert ("4321" in "".join(read)) == sees
            assert "Travel is 12" in "".join(read)
            assert events[-1]["answer"]["partly_private"] == (not sees)
            assert "4321" not in json.dumps(events) and "Leadership" not in json.dumps(events)


def test_the_quiet_line_is_only_for_the_chosen_reports(client, owner, budget):  # noqa: F811
    log_in(client, "manager")
    acme = report_ids(owner)["ACME"]
    assert not ask(client, [acme])[-1]["answer"]["partly_private"]
    assert ask(client, [acme, budget])[-1]["answer"]["partly_private"]
    log_in(client, "employee")  # they do not see the report at all, so nothing is said
    assert not ask(client, [acme, budget])[-1]["answer"]["partly_private"]


def test_statements_and_the_agent_tools_skip_a_private_page(pool, owner):  # noqa: F811
    report_id = load(
        owner,
        [OPEN, page(2, "Total assets were 4321", statement="balance sheet")],
        group="Finance",
    )
    wanted = {"subject": "Department budget", "which": "balance sheet"}
    assert "4321" in Tools(choose(pool, "manager", "BUDG")).run("statement", wanted)
    mark(owner, "admin", report_id, 2, 2, "Leadership")
    assert "4321" not in Tools(choose(pool, "manager", "BUDG")).run("statement", wanted)
    assert "4321" in Tools(choose(pool, "admin", "BUDG")).run("statement", wanted)


def test_the_cited_page_hides_what_is_private(client, owner, budget):  # noqa: F811
    path = f"/reports/{budget}/pages"
    log_in(client, "manager")
    assert client.get(f"{path}/2").status_code == 404
    assert client.get(f"{path}/2").json() == client.get(f"{path}/99").json()
    # Pages are marked whole, but the rule is on passages, so a page can also show only some.
    owner.execute(
        "update passages set page_index = 1 where report_id = %s and page_index = 2", [budget]
    )
    shown = client.get(f"{path}/1").json()["passages"]
    assert [passage["id"] for passage in shown] == [OPEN["id"]]
    log_in(client, "admin")
    assert len(client.get(f"{path}/1").json()["passages"]) == 2


def test_the_picture_of_a_page_is_as_private_as_its_words(client, owner, budget):  # noqa: F811
    for number in (1, 2, 3):
        owner.execute("insert into page_pictures values (%s, %s, 'png')", [budget, number])

    def opened(username):
        log_in(client, username)
        paths = [f"/reports/{budget}/pages/{number}/picture" for number in (1, 2, 3, 99)]
        return [client.get(path).status_code for path in paths]

    assert opened("admin") == [200, 200, 200, 404]
    assert opened("manager") == [200, 404, 200, 404]
    assert opened("employee") == [404, 404, 404, 404]
    # One private passage is enough to close the picture, because it shows the whole page.
    owner.execute(
        "update passages set page_index = 1 where report_id = %s and page_index = 2", [budget]
    )
    assert opened("manager") == [404, 404, 200, 404]
    page = client.get(f"/reports/{budget}/pages/1").json()
    assert page["passages"] and not page["has_picture"]


def test_who_may_mark(client, owner, pool, budget):  # noqa: F811
    def post(first, last, group, report_id=budget):
        body = {"first_page": first, "last_page": last, "group": group}
        response = client.post(f"/reports/{report_id}/private-pages", json=body)
        return response.status_code, response.text

    log_in(client, "employee")
    assert post(1, 1, "Everyone")[0] == 403
    assert client.get(f"/reports/{budget}/pages").status_code == 403

    log_in(client, "manager")
    assert "not in a group" in post(1, 1, "Leadership")[1]
    assert post(1, 1, "Finance", report_ids(owner)["PAY"])[0] == 403
    assert [p["page_index"] for p in client.get(f"/reports/{budget}/pages").json()] == [1, 3]
    # A page they cannot read stays private, and nothing tells them so.
    assert post(1, 3, "Finance") == (204, "")
    assert pages_read(pool, "manager", budget) == (1, 3)
    assert post(2, 2, "Finance") == post(50, 50, "Finance")
    assert post(2, 2, "Finance")[0] == 403

    log_in(client, "admin")
    listed = client.get(f"/reports/{budget}/pages").json()
    assert [(p["page_index"], p["readers"]) for p in listed] == [
        (1, "Finance"),
        (2, "Leadership"),
        (3, "Finance"),
    ]
    assert post(2, 2, "Finance")[0] == 204
    assert pages_read(pool, "manager", budget) == (1, 2, 3)


def test_a_table_that_repeats_private_headings_is_not_left_open(owner, pool):  # noqa: F811
    goes_on = page(3, f"{INHERITED}\n| Secret heading |", statement="balance sheet")
    report_id = load(owner, [OPEN, HIDDEN, goes_on], group="Finance")
    with pytest.raises(StoreError, match="sheet 3 goes on"):
        mark(owner, "admin", report_id, 2, 2, "Leadership")
    assert pages_read(pool, "manager", report_id) == (1, 2, 3)
    mark(owner, "admin", report_id, 2, 3, "Leadership")
    assert pages_read(pool, "manager", report_id) == (1,)


def test_a_part_of_a_file_without_pages_is_named_by_its_place(client, owner, pool):  # noqa: F811
    goes_on = page(3, f"{INHERITED}\n| Secret heading |", statement="balance sheet")
    places = ["lines 1 to 60", "lines 61 to 118", "lines 119 to 130"]
    parts = zip([OPEN, HIDDEN, goes_on], places, strict=True)
    report_id = load(owner, [part | {"place": place} for part, place in parts], group="Finance")
    with pytest.raises(StoreError, match="lines 119 to 130 goes on"):
        mark(owner, "admin", report_id, 2, 2, "Leadership")
    log_in(client, "manager")
    assert [p["place"] for p in client.get(f"/reports/{report_id}/pages").json()] == places
    assert client.get(f"/reports/{report_id}/pages/2").json()["place"] == places[1]


def test_other_names_printed_only_on_a_private_page_are_hidden(owner, pool, budget):  # noqa: F811
    upload.save_names(
        owner,
        owner.execute("select office_id from reports limit 1").fetchone()[0],
        "BUDG",
        ["layoffs", "travel"],
        1,
    )
    seen = {}
    for username in ("employee", "manager", "admin"):
        with Library(pool, username, SETTINGS).connection() as connection:
            rows = connection.execute("select name from names").fetchall()
        seen[username] = {row["name"] for row in rows}
    assert seen == {"employee": set(), "manager": {"travel"}, "admin": {"layoffs", "travel"}}


# ---------- New versions ----------


def note_of(owner, report_id):  # noqa: F811
    return owner.execute("select note from reports where id = %s", [report_id]).fetchone()[0]


def test_a_new_version_keeps_the_mark_of_a_page_that_did_not_change(owner, pool, budget):  # noqa: F811
    # One page more at the start, so the private page has another number now.
    moved = [
        page(1, "A new first page"),
        page(2, OPEN["text"]),
        page(3, SECRET),
        page(4, "Travel is 13"),
    ]
    report_id = load(owner, moved, group="Finance")
    assert pages_read(pool, "manager", report_id) == (1, 2, 4)
    assert pages_read(pool, "admin", report_id) == (1, 2, 3, 4)
    assert note_of(owner, report_id) is None


def test_a_new_version_with_a_changed_private_page_is_closed_until_marked(owner, pool, budget):  # noqa: F811
    report_id = load(owner, [OPEN, page(2, "Layoffs of 5000 people"), LAST], group="Finance")
    assert pages_read(pool, "manager", report_id) == ()
    assert pages_read(pool, "admin", report_id) == (1, 2, 3)
    assert "Only Leadership can read this" in note_of(owner, report_id)
    mark(owner, "admin", report_id, 1, 1, "Finance")
    mark(owner, "admin", report_id, 3, 3, "Finance")
    assert pages_read(pool, "manager", report_id) == (1, 3)
    assert note_of(owner, report_id) is None


def test_pages_private_to_two_groups_are_never_mixed_up(owner, pool):  # noqa: F811
    report_id = load(owner, FILE, group="Everyone")
    mark(owner, "admin", report_id, 2, 2, "Leadership")
    mark(owner, "admin", report_id, 3, 3, "Finance")
    changed = [OPEN, page(2, "Layoffs of 5000 people"), LAST]
    with pytest.raises(StoreError, match="more than one group"):
        load(owner, changed, group="Everyone")
    assert pages_read(pool, "employee", report_id) == (1,)  # the loaded version is as it was
    report_id = load(owner, changed, group="Everyone", readers="Leadership")
    assert pages_read(pool, "manager", report_id) == (3,)  # this one did not change
    assert pages_read(pool, "admin", report_id) == (1, 2, 3)


def html(private):
    return (
        "<html><head><title>Hiring plan 2027</title></head><body><p>Hiring plan 2027</p>"
        "<p>We plan to hire 40 people in 2027.</p>"
        f'<p style="page-break-before:always">{private}</p></body></html>'
    )


def test_someone_who_cannot_read_all_cannot_open_it_with_a_new_file(owner, pool, tmp_path):  # noqa: F811
    path = tmp_path / "hiring.html"
    path.write_text(html("Pay is 50 thousand"), encoding="utf-8")
    loaded, state, _ = add(owner, path, group="Finance")
    assert state == "Ready"
    mark(owner, "admin", loaded, 2, 2, "Leadership")

    with pytest.raises(StoreError, match="not open to you"):
        upload.remove_report(owner, "manager", loaded)

    path.write_text(html("Pay is 60 thousand"), encoding="utf-8")

    def never(texts, settings):
        raise AssertionError("This must be found before anything is spent.")

    _, state, note = add(owner, path, group="Finance", embed=never)
    assert state == "Needs attention" and "Ask someone who can read all of it" in note
    assert pages_read(pool, "manager", loaded) == (1,)

    newer, state, note = add(owner, path, username="admin", group="Finance")
    assert state == "Ready" and "Only Leadership" in note
    assert pages_read(pool, "manager", newer) == ()
    assert pages_read(pool, "admin", newer) == (1, 2)


def test_an_upload_can_start_closed(client, owner, pool, tmp_path):  # noqa: F811
    path = tmp_path / "hiring.html"
    path.write_text(html("Pay is 50 thousand"), encoding="utf-8")
    file = path.read_bytes()
    with pytest.raises(StoreError, match="not in a group called Leadership"):
        upload.begin_report(
            owner, SETTINGS, "manager", path.name, "Finance", file, readers="Leadership"
        )
    with pytest.raises(StoreError, match="nobody is kept out"):
        upload.begin_report(
            owner, SETTINGS, "admin", path.name, "Finance", file, readers="Everyone"
        )
    log_in(client, "admin")
    assert client.get("/me").json()["narrower_groups"] == {
        "Everyone": ["Finance", "Leadership"],
        "Finance": ["Leadership"],
        "Leadership": [],
    }
    headers = {"X-File-Name": path.name, "X-Group": "Finance", "X-Readers": "Leadership"}
    report_id = client.post("/reports", content=file, headers=headers).json()["id"]
    for _ in range(100):
        [state] = owner.execute("select state from reports where id = %s", [report_id]).fetchone()
        if state != "Loading":
            break
        server.time.sleep(0.05)
    assert state == "Ready"
    assert pages_read(pool, "manager", report_id) == ()
    mark(owner, "admin", report_id, 1, 1, "Finance")
    assert pages_read(pool, "manager", report_id) == (1,)


def test_notes_about_private_pages_are_only_for_managers(client, owner):  # noqa: F811
    report_id = load(owner, FILE, group="Everyone")
    owner.execute("update reports set note = 'Mark the pages' where id = %s", [report_id])
    for username, sees in (("employee", False), ("manager", True)):
        log_in(client, username)
        assert ("Mark the pages" in client.get("/reports").text) == sees


def test_the_made_up_budget_has_a_page_that_can_be_private(owner, pool):  # noqa: F811
    report_id, *_ = add(owner, SAMPLES / "department-budget.html", "admin", "Finance")
    mark(owner, "admin", report_id, 2, 2, "Leadership")
    for username, sees in (("manager", False), ("admin", True)):
        chosen = choose(pool, username, "MARKETING.BUDGET")
        chosen.embed_question = lambda question: np.ones(4096, dtype=np.float32)
        found = chosen.passages("Which single cost needs approval?")
        assert any("$100 thousand" in passage["text"] for passage in found) == sees
