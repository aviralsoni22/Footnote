"""Who can see what, and search, against a real Postgres. No key, network or cost.

Needs the database from docker-compose.yml. Works in a database of its own, footnote_test.
"""

import json
import os
from contextlib import closing

import numpy as np
import psycopg
import pytest

from app import load as loader
from app.agent import run_agent
from app.ask import answer_question
from app.config import Settings, get_settings
from app.database import Library, StoreError, connect, shorten
from app.llm import Reply
from app.migrate import migrate
from app.search import QuestionError, SearchIndex
from app.tools import ToolError, Tools
from tests.conftest import DATA, SERVER

LOCAL = f"@{SERVER}"
SETTINGS = Settings(
    _env_file=None,
    database_url=f"postgresql://footnote_app{LOCAL}",
    database_owner_url=f"postgresql://footnote_owner{LOCAL}",
    demo_login=True,
    password_memory_kib=64,  # fast, as every test signs in
    password_rounds=1,
    database_connections=1,  # everyone shares one connection, so nothing may be left behind on it
)
OWNER = SETTINGS.database_owner_url.get_secret_value()


def chunk(code, subject, number, text, year=2026, statement=None, form="10-K"):
    return {
        "id": f"{code}-{year}-1-{number}",
        "code": code,
        "subject": subject,
        "year": year,
        "period": str(year),
        "report_type": form,
        "section": "Item 7",
        "kind": "table" if statement else "text",
        "statement": statement,
        "page_index": 1,
        "printed_page": None,
        "text": text,
    }


ACME = [
    chunk("ACME", "Acme Inc.", 1, "Revenue was 331,839 million"),
    chunk("ACME", "Acme Inc.", 2, "Employees work in many countries"),
    chunk("ACME", "Acme Inc.", 3, "Total assets were 5", statement="balance sheet"),
]
COLA = [chunk("KO", "COCA COLA CO", 1, "Revenue came from drinks")]
BUDGET = [chunk("BUDG", "Department budget", 1, "Revenue target is 555 million")]
SALARY = [chunk("PAY", "Salary review", 1, "Revenue bonus is 777 million")]
VECTORS = np.eye(4, 4096, dtype=np.float32)


@pytest.fixture(scope="module")
def database():
    try:
        server = psycopg.connect(
            OWNER.replace("footnote_test", "postgres"), autocommit=True, connect_timeout=2
        )
    except psycopg.OperationalError:
        if os.environ.get("CI"):
            raise  # there, a skipped test would look like a pass
        pytest.skip("the database is not running, so access rules were not tested")
    with closing(server):
        server.execute("drop database if exists footnote_test with (force)")
        server.execute("create database footnote_test")
        yield
        server.execute("drop database if exists footnote_test with (force)")


@pytest.fixture
def owner(database):
    with psycopg.connect(OWNER, autocommit=True) as connection:
        connection.execute("drop schema public cascade; create schema public")
        migrate(connection)
        loader.add_demo_office(connection)
        loader.add_demo_passwords(connection, SETTINGS)
        for chunks, group in (
            (ACME, "Everyone"),
            (COLA, "Everyone"),
            (BUDGET, "Finance"),
            (SALARY, "Leadership"),
        ):
            add(connection, chunks, group=group)
        yield connection


@pytest.fixture
def pool(owner):
    with closing(connect(SETTINGS)) as pool:
        yield pool


def add(connection, chunks, **where):
    numbers = list(range(len(chunks)))
    return loader.load_report(connection, SETTINGS, chunks, VECTORS[numbers], numbers, **where)


def choose(pool, username, *codes):
    library = Library(pool, username, SETTINGS)
    wanted = [r["id"] for r in library.reports() if not codes or r["code"] in codes]
    chosen = library.choose(wanted)
    chosen.embed_question = lambda question: VECTORS[0]
    return chosen


def codes_in(passages):
    return {passage["code"] for passage in passages}


def test_starting_fresh_keeps_the_vector_add_on(owner):
    """On a hosted database we may not be allowed to put it back."""
    owner.execute(loader.DELETE_EVERYTHING)
    left = "select count(*) from pg_class where relnamespace = 'public'::regnamespace"
    assert owner.execute(left).fetchone() == (0,)
    assert owner.execute("select from pg_extension where extname = 'vector'").fetchone() is not None
    assert migrate(owner)


def test_each_role_sees_only_its_own_reports(pool):
    seen = {
        name: {report["code"] for report in Library(pool, name, SETTINGS).reports()}
        for name in ("admin", "employee", "manager")  # most access first, on the same connection
    }
    assert seen == {
        "employee": {"ACME", "KO"},
        "manager": {"ACME", "KO", "BUDG"},
        "admin": {"ACME", "KO", "BUDG", "PAY"},
    }


def test_a_hidden_report_cannot_be_found_or_chosen(pool, owner):
    [hidden] = owner.execute("select id from reports where code = 'PAY'").fetchone()
    library = Library(pool, "employee", SETTINGS)
    with pytest.raises(QuestionError, match="at least one report"):
        library.choose([hidden])
    chosen = library.choose([hidden, *(r["id"] for r in library.reports())])
    chosen.embed_question = lambda question: VECTORS[0]
    for mode in ("keyword", "meaning", "combined", "balanced"):
        for question in ("Revenue bonus 777", "Salary review revenue", "PAY revenue"):
            assert codes_in(chosen.search(question, mode=mode)) <= {"ACME", "KO"}
    assert chosen.codes_named_in("Salary review of Acme") == {"ACME"}


def test_postgres_enforces_access_on_its_own(pool):
    """Plain queries that ask for everything, in every table that holds report text."""
    tables = ("reports", "passages", "vectors", "words")
    library = Library(pool, "employee", SETTINGS)
    allowed = {report["id"] for report in library.reports()}
    with library.connection() as connection:
        for table in tables:
            column = "id" if table == "reports" else "report_id"
            rows = connection.execute(f"select distinct {column} as id from {table}").fetchall()
            assert {row["id"] for row in rows} == allowed
    with pool.connection() as connection:  # the same connection, with nobody signed in
        for table in tables:
            assert connection.execute(f"select count(*) as n from {table}").fetchone()["n"] == 0


@pytest.mark.parametrize(
    "command",
    [
        "delete from reports",
        "update report_groups set group_id = 1",
        "insert into user_groups values (1, 3)",
        "select * from user_groups",
        "alter table reports disable row level security",
    ],
)
def test_the_app_cannot_change_or_read_access(pool, command):
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        Library(pool, "admin", SETTINGS).connection() as connection,
    ):
        connection.execute(command)


def test_the_owner_may_not_answer_questions(owner):
    """The owner of the tables is not limited by the access rules."""
    with (
        closing(
            connect(SETTINGS.model_copy(update={"database_url": SETTINGS.database_owner_url}))
        ) as pool,
        pytest.raises(StoreError, match="footnote_app"),
    ):
        Library(pool, "admin", SETTINGS)


def test_another_office_sees_nothing(pool, owner):
    owner.execute("insert into offices (name) values ('Other office')")
    owner.execute(
        "insert into users (office_id, username, role) "
        "select id, 'stranger', 'Admin' from offices where name = 'Other office'"
    )
    # Even if someone puts them in a group of the demo office by mistake.
    owner.execute(
        "insert into user_groups select users.id, groups.id from users, groups "
        "where username = 'stranger'"
    )
    assert Library(pool, "stranger", SETTINGS).reports() == []


def test_nothing_from_an_unticked_report_reaches_the_model(pool):
    """Records every message sent to a model, for a simple question and for the agent."""
    messages = []

    def ask(instructions, message):
        messages.append(message)
        first = json.dumps(
            {
                "tools": [
                    {"tool": "search", "subject": "Coca-Cola", "query": "drinks"},
                    {"tool": "search", "subject": "Acme", "query": "Coca-Cola drinks"},
                    {"tool": "statement", "subject": "KO", "which": "balance sheet"},
                ]
            }
        )
        text = first if len(messages) == 2 else '{"answer": "NOT_FOUND"}'
        return Reply(text, "fake", "fake", 100, 10, 0.001, 0.1)

    chosen = choose(pool, "admin", "ACME")
    question = "Compare the revenue of Coca-Cola, the salary review and Acme"
    answer_question(question, chosen, ask=ask)
    run_agent(question, chosen, ask=ask, settings=SETTINGS)
    assert len(messages) == 3
    everything = "\n".join(messages)
    assert "331,839" in everything
    for unticked in (*COLA, *BUDGET, *SALARY):
        assert unticked["text"] not in everything
        assert unticked["id"] not in everything


def test_the_agent_cannot_open_an_unticked_report(pool):
    tools = Tools(choose(pool, "admin", "ACME"))
    with pytest.raises(ToolError, match="no single subject"):
        tools.run("search", {"subject": "Coca-Cola", "query": "revenue"})


def test_no_choice_means_no_search_and_no_model_call(pool):
    library = Library(pool, "admin", SETTINGS)
    with pytest.raises(QuestionError, match="at least one report"):
        library.choose([])
    chosen = choose(pool, "admin", "ACME")
    assert chosen.search("revenue", codes=set()) == []  # empty is nothing, never everything
    assert chosen.search("revenue", codes={"KO"}) == []


def test_too_many_subjects_stops_before_the_model(pool):
    chosen = choose(pool, "admin")
    chosen.max_subjects = 1

    def ask(*_):
        raise AssertionError("the model was called")

    for answer in (answer_question, run_agent):
        with pytest.raises(QuestionError, match="up to 1"):
            answer("Compare Acme and Coca-Cola", chosen, ask=ask)


def test_search_gives_the_same_order_as_the_in_memory_search(pool):
    chosen = choose(pool, "employee")
    chunks = ACME + COLA
    vectors = shorten(np.concatenate([VECTORS[:3], VECTORS[:1]]))
    in_memory = SearchIndex(chunks, vectors, range(4), lambda _: shorten(VECTORS[1]))
    chosen.embed_question = lambda _: VECTORS[1]
    for question in ("revenue drinks 331,839", "Coca-Cola's revenue", "KO revenue", "employees"):
        for mode in ("keyword", "meaning", "balanced"):
            ours = [c["id"] for c in chosen.search(question, mode=mode)]
            assert ours == [c["id"] for c in in_memory.search(question, mode=mode)]
        ours = [c["id"] for c in chosen.passages(question)]
        assert ours == [c["id"] for c in in_memory.passages(question)]


def test_the_years_in_a_question_choose_the_reports(pool, owner):
    for year in (2024, 2025):
        add(owner, [chunk("ACME", "Acme Inc.", 9, f"Assets, {year}", year, "balance sheet")])
    chosen = choose(pool, "employee")
    assert chosen.years("ACME") == [2024, 2025, 2026]

    def statements(question):
        found = [c for c in chosen.passages(question) if c["statement"]]
        return {c["year"] for c in found}

    assert statements("Acme assets in 2025") == {2025}
    assert statements("How did Acme assets change from 2024 to 2026?") == {2024, 2026}
    assert statements("Acme assets in 2023") == {2024}  # the next report prints earlier years
    assert chosen.years_to_use("ACME", "Acme assets in 2030") == set()
    # "the group" can only mean Acme when no other subject is chosen.
    acme = choose(pool, "employee", "ACME")
    found = acme.passages("What were the assets of the group in 2025?")
    assert {c["year"] for c in found if c["statement"]} == {2025}
    # With no year named, search covers all of them, and the newest statement is always added.
    assert "ACME-2026-1-3" in {c["id"] for c in chosen.passages("Acme assets")}
    old = Tools(chosen, "Acme assets in 2024").run(
        "statement", {"subject": "Acme", "which": "balance sheet"}
    )
    assert "ACME-2024-1-9" in old
    assert "ACME-2026-1-3" not in old


def test_a_corrected_report_is_kept_beside_the_original(pool, owner):
    fixed = chunk("ACME", "Acme Inc.", 1, "Revenue was 332,000 million", form="10-K/A")
    add(owner, [fixed | {"id": "ACME-2026A-1-1"}])
    library = Library(pool, "employee", SETTINGS)
    versions = [r for r in library.reports() if r["code"] == "ACME"]
    assert [r["report_type"] for r in versions] == ["10-K", "10-K/A"]
    only_original = library.choose([versions[0]["id"]])
    assert "ACME-2026A-1-1" not in {
        c["id"] for c in only_original.search("revenue", mode="keyword")
    }


def test_reloading_replaces_and_a_failed_load_changes_nothing(pool, owner):
    add(owner, [chunk("ACME", "Acme Inc.", 1, "Revenue was 5")])
    chosen = choose(pool, "employee", "ACME")
    assert [c["text"] for c in chosen.search("revenue")] == ["Revenue was 5"]
    broken = [chunk("ACME", "Acme Inc.", 1, "Half loaded")] * 2  # the same label twice
    with pytest.raises(psycopg.errors.UniqueViolation):
        add(owner, broken)
    with pytest.raises(StoreError, match="no group"):
        add(owner, ACME, group="Nobody")
    chosen = choose(pool, "employee", "ACME")
    assert [c["text"] for c in chosen.search("revenue")] == ["Revenue was 5"]


def test_a_long_table_in_pieces_is_returned_once(pool, owner):
    loader.load_report(owner, SETTINGS, COLA, VECTORS[:2], [0, 0])
    assert owner.execute("select count(*) from vectors").fetchone()[0] == 7
    assert [c["id"] for c in choose(pool, "employee").search("KO drinks")] == ["KO-2026-1-1"]


def test_another_embedding_model_is_refused(pool):
    other = SETTINGS.model_copy(update={"embedding_model": "other/model"})
    with pytest.raises(StoreError, match="another embedding model"):
        Library(pool, "admin", other).choose_all()


def test_unknown_person_and_stopped_database_say_what_is_wrong(pool):
    with pytest.raises(StoreError, match="no user called"):
        Library(pool, "nobody", SETTINGS)
    stopped = SETTINGS.model_copy(
        update={
            "database_url": Settings(
                _env_file=None, database_url="host=127.0.0.1 port=1"
            ).database_url
        }
    )
    with (
        closing(connect(stopped)) as nowhere,
        pytest.raises(StoreError, match="docker compose up -d"),
    ):
        nowhere.timeout = 0.5
        Library(nowhere, "admin", stopped)


def test_loader_fills_and_updates_one_subject(owner, monkeypatch, capsys):
    saved = ([*ACME, *COLA], VECTORS, np.array([0, 1, 2, 3]))
    monkeypatch.setattr(loader, "read_index", lambda settings: saved)
    assert loader.load(owner, SETTINGS, fresh=True) == 2
    assert loader.load(owner, SETTINGS, {"KO"}) == 2
    with pytest.raises(StoreError, match="TSLA"):
        loader.load(owner, SETTINGS, {"TSLA"})


def test_each_database_update_runs_once_and_in_order(owner, tmp_path):
    assert migrate(owner) == []  # the fixture has run them all
    (tmp_path / "102_colour.sql").write_text("alter table offices add colour text")
    (tmp_path / "103_fill.sql").write_text("update offices set colour = 'red'")
    assert migrate(owner, tmp_path) == ["102_colour.sql", "103_fill.sql"]
    assert migrate(owner, tmp_path) == []
    (tmp_path / "104_good.sql").write_text("update offices set colour = 'blue'")
    (tmp_path / "105_bad.sql").write_text("update no_such_table set x = 1")
    with pytest.raises(psycopg.errors.UndefinedTable):
        migrate(owner, tmp_path)
    assert owner.execute("select colour from offices").fetchone() == ("red",)  # all or none


def test_a_database_from_before_the_updates_is_not_touched(owner):
    owner.execute("drop table migrations")
    with pytest.raises(StoreError, match="--fresh"):
        migrate(owner)


def test_a_query_that_takes_too_long_is_stopped(pool):
    library = Library(pool, "admin", SETTINGS.model_copy(update={"database_seconds": 1}))
    with pytest.raises(StoreError), library.connection() as connection:
        connection.execute("select pg_sleep(3)")


def test_tests_cannot_reach_real_data():
    settings = get_settings()
    for address in (settings.database_url, settings.database_owner_url):
        assert address.get_secret_value().endswith("/footnote_test")
    assert settings.openrouter_api_key.get_secret_value() == ""
    with pytest.raises(PermissionError, match="tmp_path"):
        (DATA / "index" / "chunks.json").open("w")


def test_equal_scores_keep_one_order(owner, pool):
    """Two passages with the same words tie, so the first one loaded comes first."""
    texts = ["Alpha beta gamma delta", "Delta gamma beta alpha", "Gamma alpha delta beta"]
    add(owner, [chunk("TIE", "Tie report", n, text) for n, text in enumerate(texts, start=1)])
    for question in ("alpha beta gamma delta", "delta beta alpha gamma", "gamma delta beta alpha"):
        found = choose(pool, "employee").search(question, mode="keyword")
        assert [c["id"] for c in found] == ["TIE-2026-1-1", "TIE-2026-1-2", "TIE-2026-1-3"]
