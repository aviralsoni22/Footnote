"""Saved answers, against a real Postgres. The model is a stand-in that counts its calls."""

import json

import numpy as np
import pytest

from app import database as app_database
from app import saved, server
from app.database import Library
from app.private import mark_pages
from app.upload import remove_report
from tests.test_database import (  # noqa: F401, some are fixtures
    SETTINGS,
    VECTORS,
    database,
    owner,
    pool,
)
from tests.test_database import add as load
from tests.test_private import FILE, SECRET, mark, person
from tests.test_server import Vectors, ask, client, log_in, model, report_ids, spent  # noqa: F401

QUESTION = "What is planned?"
OPEN_ANSWER = "Revenue target is 555 million [BUDG-2026-1-1]."
PRIVATE_ANSWER = "Layoffs of 4321 people [BUDG-2026-2-1]."


@pytest.fixture
def calls(monkeypatch):
    """What the model was asked. Whoever may read the private page gets it in the answer."""
    made = []

    def write(instructions, message, **options):
        made.append(message)
        text = PRIVATE_ANSWER if SECRET in message else OPEN_ANSWER
        return model(text)(instructions, message)

    monkeypatch.setattr(server, "ask_model", write)
    return made


@pytest.fixture
def budget(owner, calls):  # noqa: F811
    """Three pages for Finance, the second only for Leadership."""
    report_id = load(owner, FILE, group="Finance")
    mark(owner, "admin", report_id, 2, 2, "Leadership")
    return report_id


def answer(client, username, report_id, question=QUESTION, **more):  # noqa: F811
    log_in(client, username)
    return ask(client, [report_id], question, **more)[-1]["answer"]


def rows(owner):  # noqa: F811
    return owner.execute("select count(*) from saved_answers").fetchone()[0]


def use(monkeypatch, **changes):
    """Settings for the calls that follow."""
    monkeypatch.setattr(server.app.state, "settings", SETTINGS.model_copy(update=changes))


def test_the_same_question_is_paid_for_once(client, owner, budget, calls):  # noqa: F811
    first = answer(client, "manager", budget)
    cost = spent(owner)
    again = answer(client, "manager", budget, f"  {QUESTION.replace(' ', '   ')} ")
    assert "saved_seconds_ago" not in first
    assert again == first | {"cost": 0, "saved_seconds_ago": again["saved_seconds_ago"]}
    assert len(calls) == 1 and spent(owner) == cost


def test_only_the_very_same_question_counts(client, budget, calls):  # noqa: F811
    for number, question in enumerate(("Costs in 2025?", "Costs in 2026?", "costs in 2026?"), 1):
        answer(client, "manager", budget, question)
        assert len(calls) == number


def test_people_share_an_answer_only_if_all_their_groups_are_the_same(client, owner, budget, calls):  # noqa: F811
    """Every pair of people, in both orders, with a report that has a private page."""
    owner.execute(
        "insert into users (office_id, username, role) "
        "select office_id, 'second ' || username, role from users"
    )
    owner.execute(
        "insert into user_groups select new.id, group_id from user_groups "
        "join users as old on old.id = user_id join users as new "
        "on new.username = 'second ' || old.username"
    )
    names = [name for [name] in owner.execute("select username from users order by id").fetchall()]
    everyone = owner.execute("select id from reports where code = 'ACME'").fetchone()[0]
    [people] = [{name: Library(server.app.state.pool, name, SETTINGS) for name in names}]
    text = {
        "source": {"report_id": everyone, "id": "ACME-2026-1-1"},
        "budget": {"report_id": budget, "id": "BUDG-2026-1-1"},
        "private": {"report_id": budget, "id": "BUDG-2026-2-1"},
    }
    assert len(names) == 6
    for writer in people.values():
        for what, source in text.items():
            owner.execute("delete from saved_answers")
            chosen = writer.choose([source["report_id"]]) if can_choose(writer, source) else None
            if not chosen:
                continue
            made = {"text": what, "refused": False, "warnings": [], "sources": [source]}
            saved.save(chosen, "the same key for all", made)  # so only Postgres can refuse
            may_write = what != "private" or "Leadership" in writer.groups()
            assert rows(owner) == may_write
            for reader in people.values():
                found = saved.find(reader, "the same key for all")
                assert bool(found) == (may_write and reader.groups() == writer.groups())


def can_choose(library, source):
    return source["report_id"] in {report["id"] for report in library.reports()}


def test_each_person_gets_the_answer_for_what_they_may_read(client, budget, calls):  # noqa: F811
    assert answer(client, "admin", budget)["text"] == PRIVATE_ANSWER
    for _ in range(2):
        shown = answer(client, "manager", budget)
        assert shown["text"] == OPEN_ANSWER and shown["partly_private"]
    assert answer(client, "admin", budget)["text"] == PRIVATE_ANSWER
    assert len(calls) == 2


def test_the_database_checks_the_sources_again(client, owner, budget, pool):  # noqa: F811
    """Even if nothing had noticed that a page became private."""
    answer(client, "manager", budget)
    owner.execute("alter table passages disable trigger pages_changed")
    owner.execute(
        "update passages set group_id = (select id from groups where name = 'Leadership') "
        "where report_id = %s",
        [budget],
    )
    assert rows(owner) == 1
    with Library(pool, "manager", SETTINGS).connection() as connection:
        assert not connection.execute("select from saved_answers").fetchall()
    with pool.connection() as connection:  # nobody is signed in
        assert not connection.execute("select from saved_answers").fetchall()


@pytest.mark.parametrize("change", ["marked", "opened", "replaced", "removed", "group"])
def test_a_changed_report_starts_afresh(client, owner, budget, calls, change):  # noqa: F811
    acme = report_ids(owner)["ACME"]
    log_in(client, "admin")
    ask(client, [budget, acme], QUESTION)
    ask(client, [acme], "What was Acme's revenue?")
    assert rows(owner) == 1  # the second answer cites a page of the budget, which was not chosen
    if change in ("marked", "opened"):
        page, group = (3, "Leadership") if change == "marked" else (2, "Finance")
        mark_pages(owner, person(owner, "admin"), budget, page, page, group)
    elif change == "replaced":
        budget = load(owner, FILE, group="Finance")
    elif change == "removed":
        remove_report(owner, "admin", budget)
    else:
        owner.execute(
            "insert into report_groups select %s, id from groups where name = 'Leadership'",
            [budget],
        )
    assert rows(owner) == 0
    if change != "removed":
        ask(client, [budget, acme], QUESTION)
        assert len(calls) == 3


def test_an_answer_written_during_a_change_is_never_given(client, owner, budget, monkeypatch):  # noqa: F811
    """A page becomes private while the model is writing about another page."""

    def slow(*given, **options):
        mark(owner, "admin", budget, 3, 3, "Leadership")
        return model(OPEN_ANSWER)(*given, **options)

    monkeypatch.setattr(server, "ask_model", slow)
    answer(client, "manager", budget)
    monkeypatch.setattr(server, "ask_model", model(OPEN_ANSWER))
    assert "saved_seconds_ago" not in answer(client, "manager", budget)


def test_answers_run_out(client, owner, budget, calls, monkeypatch):  # noqa: F811
    use(monkeypatch, saved_answer_hours=2)
    answer(client, "manager", budget)
    owner.execute("update saved_answers set saved_at = now() - interval '119 minutes'")
    assert 7140 <= answer(client, "manager", budget)["saved_seconds_ago"] < 7200
    owner.execute("update saved_answers set saved_at = now() - interval '2 hours'")
    assert "saved_seconds_ago" not in answer(client, "manager", budget)
    assert len(calls) == 2 and rows(owner) == 1  # the old one was deleted


def test_the_oldest_go_when_there_are_too_many(client, owner, budget, calls, monkeypatch):  # noqa: F811
    for number in range(4):
        answer(client, "manager", budget, f"Question {number}?")
        owner.execute("update saved_answers set saved_at = saved_at - interval '1 minute'")
    saved.forget_old(server.app.state.pool, SETTINGS.model_copy(update={"saved_answers_most": 2}))
    assert rows(owner) == 2
    answer(client, "manager", budget, "Question 3?")
    assert len(calls) == 4


def test_saving_can_be_turned_off(client, owner, budget, calls, monkeypatch):  # noqa: F811
    answer(client, "manager", budget)
    use(monkeypatch, saved_answer_hours=0)
    answer(client, "manager", budget)
    assert len(calls) == 2
    saved.forget_old(server.app.state.pool, server.app.state.settings)  # as at every start
    assert rows(owner) == 0


@pytest.mark.parametrize("change", ["code", "model", "steps"])
def test_what_can_change_the_answer_starts_afresh(client, budget, calls, monkeypatch, change):  # noqa: F811
    answer(client, "manager", budget)
    if change == "code":
        monkeypatch.setattr(saved, "CODE", "after an edit")
    if change == "model":
        use(monkeypatch, llm_model="another/model")
    assert "saved_seconds_ago" not in answer(
        client, "manager", budget, several_steps=change == "steps"
    )
    assert len(calls) > 1


def test_any_edit_to_the_app_changes_the_code_hash(tmp_path):
    (tmp_path / "ask.py").write_text("Answer in one sentence.")
    before = saved.hash_of_code(tmp_path)
    assert saved.hash_of_code(tmp_path) == before
    (tmp_path / "ask.py").write_text("Answer in two sentences.")
    assert saved.hash_of_code(tmp_path) != before


@pytest.mark.parametrize(
    "text", ["NOT FOUND: no plans.", "It is 999 million [BUDG-2026-1-1].", "Nobody knows."]
)
def test_only_clean_answers_are_saved(client, owner, budget, monkeypatch, text):  # noqa: F811
    monkeypatch.setattr(server, "ask_model", model(text))
    answer(client, "manager", budget)
    assert rows(owner) == 0


def test_asking_again_replaces_the_saved_answer(client, owner, budget, calls, monkeypatch):  # noqa: F811
    answer(client, "manager", budget)
    newer = "Travel is 12 thousand [BUDG-2026-3-1]."
    monkeypatch.setattr(server, "ask_model", model(newer))
    assert answer(client, "manager", budget)["text"] == OPEN_ANSWER
    assert "saved_seconds_ago" not in answer(client, "manager", budget, ask_again=True)
    assert answer(client, "manager", budget)["text"] == newer
    monkeypatch.setattr(server, "ask_model", model("NOT FOUND: no plans."))
    answer(client, "manager", budget, ask_again=True)
    assert rows(owner) == 0  # the old answer does not come back


def test_a_saved_answer_is_given_when_the_budget_is_used_up(client, budget, monkeypatch):  # noqa: F811
    answer(client, "manager", budget)
    monkeypatch.setattr(server, "set_aside", lambda library: pytest.fail("this costs nothing"))
    assert answer(client, "manager", budget)["cost"] == 0


def test_a_broken_cache_never_breaks_a_question(client, owner, budget, calls, capfd):  # noqa: F811
    owner.execute("drop table saved_answers cascade")
    for again in (False, True):
        assert answer(client, "manager", budget, ask_again=again)["text"] == OPEN_ANSWER
    assert len(calls) == 2


def test_the_question_is_not_stored(client, owner, budget):  # noqa: F811
    answer(client, "manager", budget)
    [row] = owner.execute("select to_jsonb(saved_answers) from saved_answers").fetchone()
    assert QUESTION not in json.dumps(row)


# ---------- The question as numbers ----------


@pytest.fixture
def embedded(client, monkeypatch):  # noqa: F811
    """The questions that were sent to the embedding model."""
    sent = []

    def embed(texts, **options):
        sent.extend(texts)
        return Vectors(np.array([VECTORS[0] / 3 + 0.1], dtype=np.float32))

    monkeypatch.setattr(app_database, "embed", embed)
    return sent


def test_a_question_is_embedded_once_for_everyone(client, owner, budget, calls, embedded):  # noqa: F811
    acme = report_ids(owner)["ACME"]
    log_in(client, "manager")
    ask(client, [budget], QUESTION)
    ask(client, [acme], QUESTION)
    answer(client, "employee", acme)
    assert len(calls) == 3 and embedded == [QUESTION]
    owner.execute("update question_vectors set saved_at = now() - interval '25 hours'")
    ask(client, [acme], QUESTION, ask_again=True)
    assert embedded == [QUESTION] * 2


def test_the_saved_numbers_are_exactly_the_same(pool, owner, embedded):  # noqa: F811
    library = Library(pool, "employee", SETTINGS)
    first, second = (library.choose_all().embed_question(QUESTION) for _ in range(2))
    assert np.array_equal(first, second) and embedded == [QUESTION]


def test_another_embedding_model_or_no_saving_embeds_again(pool, owner):  # noqa: F811
    def vector(number, **changes):
        settings = SETTINGS.model_copy(update=changes)
        library = Library(pool, "employee", settings)
        return saved.vector_of(QUESTION, library, lambda: np.full(3, number, np.float32))[0]

    assert [vector(1), vector(2), vector(3, embedding_model="other")] == [1, 1, 3]
    assert vector(4, saved_answer_hours=0) == 4
    owner.execute("drop table question_vectors cascade")
    assert vector(5) == 5  # a broken cache never breaks a question
