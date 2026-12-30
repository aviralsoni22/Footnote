"""Loading, replacing and removing reports, against a real Postgres. Models are stand-ins."""

import json
import time
from pathlib import Path

import numpy as np
import psycopg
import pytest

from app import server, upload
from app.database import Library, StoreError
from app.embeddings import Embedded
from app.llm import KeyRefused, LLMError, NotCharged, Reply
from app.reports import read_report
from app.search import QuestionError
from tests.make_docx import make_docx, p
from tests.make_pdf import LOCKED, make_pdf
from tests.test_database import SETTINGS, database, owner, pool  # noqa: F401, they are fixtures

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
STATEMENTS = {
    "Income": ("Revenues", "NetIncomeLoss", "EarningsPerShareBasic"),
    "Balance": ("Assets", "LiabilitiesAndStockholdersEquity"),
    "Cash": (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInInvestingActivities",
    ),
}


def annual_report(folder, subject="Alphabet Inc.", code="GOOGL", form="10-K", sales="350", skip=()):
    facts = {
        "EntityRegistrantName": subject,
        "TradingSymbol": code,
        "DocumentType": form,
        "DocumentFiscalYearFocus": "2026",
    }
    cover = "".join(f'<nonNumeric name="dei:{n}">{v}</nonNumeric> ' for n, v in facts.items())
    tables = "".join(
        "<table><tr><td></td><td>2026</td></tr>"
        + "".join(
            f'<tr><td>{n}</td><td><nonFraction name="g:{n}">{sales}</nonFraction></td></tr>'
            for n in names
        )
        + "</table>"
        for title, names in STATEMENTS.items()
        if title not in skip
    )
    path = folder / f"{code}-{form.replace('/', '')}.html"
    path.write_text(
        f"<html><body><p>{cover}</p><p>Google and Search are used by the company.</p>{tables}"
        "<p>1</p></body></html>",
        encoding="utf-8",
    )
    return path


def fake_embed(texts, settings):
    return Embedded(np.ones((len(texts), 4096), dtype=np.float32), 0, 0.0)


def says(text):
    return lambda instructions, message: Reply(text, "fake", "fake", 1, 1, 0.0, 0.1)


def add(connection, path, username="manager", group="Everyone", ask=None, embed=fake_embed):
    report_id, _ = upload.begin_report(
        connection, SETTINGS, username, path.name, group, path.read_bytes()
    )
    try:
        while upload.load_next(connection, SETTINGS, embed=embed, ask=ask or says("[]")):
            connection.execute("update uploads set next_try = now()")  # do not wait to try again
    finally:
        connection.execute("select pg_advisory_unlock_all()")
    row = connection.execute("select state, note from reports where id = %s", [report_id])
    return report_id, *row.fetchone()


def test_an_uploaded_report_can_be_searched_and_found_by_another_name(owner, pool, tmp_path):  # noqa: F811
    report_id, state, note = add(owner, annual_report(tmp_path), ask=says('["Google"]'))
    assert (state, note) == ("Ready", None)
    chosen = Library(pool, "employee", SETTINGS).choose_all()
    assert chosen.codes_named_in("What were Google's sales?") == {"GOOGL"}
    assert chosen.codes_named_in("What were Alphabet's sales?") == {"GOOGL"}
    found = chosen.search("Google revenues", mode="keyword")
    assert {passage["report_id"] for passage in found} == {report_id}
    assert {c["statement"] for c in chosen.statements("GOOGL")} == {
        "income statement",
        "balance sheet",
        "cash flow statement",
    }


def test_only_sensible_names_are_kept():
    chunks = [{"subject": "Alphabet Inc.", "text": "Google and YouTube. The company sells ads."}]
    asked = ["Google", "google", "Alphabet Inc", "the Company", "Bing", 5, "ad"]
    assert upload.suggest_names(chunks, says(json.dumps(asked))) == ["google"]
    assert upload.suggest_names(chunks, says('```json\n["YouTube"]\n```')) == ["youtube"]
    for useless in ("Google", '{"names": ["Google"]}', ""):
        assert upload.suggest_names(chunks, says(useless)) == []


def test_a_name_means_one_subject_and_a_clash_is_noted(owner, pool, tmp_path):  # noqa: F811
    add(owner, annual_report(tmp_path), ask=says('["Google"]'))
    other = annual_report(tmp_path, subject="Search Corp", code="SRCH")
    _, state, note = add(owner, other, ask=says('["Google", "Search"]'))
    assert state == "Ready"
    assert "google" in note
    rows = owner.execute("select name, code from names").fetchall()
    assert rows == [("google", "GOOGL")]


def test_a_failed_names_call_does_not_stop_the_report(owner, tmp_path):  # noqa: F811
    def ask(*_):
        raise LLMError("no reply")

    assert add(owner, annual_report(tmp_path), ask=ask)[1] == "Ready"


def test_a_report_with_missing_parts_is_held_back_with_the_reason(owner, pool, tmp_path):  # noqa: F811
    report_id, state, note = add(owner, annual_report(tmp_path, skip=("Cash",)))
    assert state == "Needs attention"
    assert "no cash flow statement" in note
    assert owner.execute(
        "select count(*) from passages where report_id = %s", [report_id]
    ).fetchone() == (0,)
    assert report_id in {r["id"] for r in Library(pool, "manager", SETTINGS).reports()}
    assert report_id not in {r["id"] for r in Library(pool, "employee", SETTINGS).reports()}
    with pytest.raises(QuestionError, match="ready"):
        Library(pool, "manager", SETTINGS).choose([report_id])


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("<html><body><p>Cut off", "could not be read"),
        ("%PDF-1.7", "could not be read"),
        ("<html><body><p>Hi</p></body></html>", "a company or title"),
        ("<html><head><title>Plan 2027</title></head><body></body></html>", "no text"),
    ],
)
def test_unusable_files_say_why(owner, tmp_path, content, reason):  # noqa: F811
    path = tmp_path / "file.html"
    path.write_text(content, encoding="utf-8")
    _, state, note = add(owner, path)
    assert state == "Needs attention"
    assert reason in note


def test_a_new_version_replaces_the_old_and_a_failed_one_does_not(owner, pool, tmp_path):  # noqa: F811
    def sales():
        chosen = Library(pool, "employee", SETTINGS).choose_all()
        return [c["text"] for c in chosen.statements("GOOGL") if "Revenues" in c["text"]]

    add(owner, annual_report(tmp_path, sales="350"))

    def broken(texts, settings):
        assert "350" in sales()[0]  # people still get the old one while the new one loads
        raise LLMError("OpenRouter took too long to reply.")

    _, state, note = add(owner, annual_report(tmp_path, sales="777"), embed=broken)
    assert state == "Needs attention"
    assert "add the file again" in note
    assert "350" in sales()[0]
    add(owner, annual_report(tmp_path, sales="999"))
    assert len(sales()) == 1
    assert "999" in sales()[0]
    add(owner, annual_report(tmp_path, form="10-K/A", sales="1,000"))
    assert len(sales()) == 2  # a corrected report is kept beside the original


def test_an_unexpected_error_never_leaves_a_report_loading(owner, tmp_path):  # noqa: F811
    def broken(texts, settings):
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        add(owner, annual_report(tmp_path), embed=broken)
    states = owner.execute("select state from reports where file_name like 'GOOGL%'").fetchall()
    assert states == [("Needs attention",)]


def test_only_managers_add_and_remove_and_only_what_they_can_see(owner, pool, tmp_path):  # noqa: F811
    path = annual_report(tmp_path)
    with pytest.raises(StoreError, match="may not add"):
        add(owner, path, username="employee")
    with pytest.raises(StoreError, match="not in a group"):
        add(owner, path, username="manager", group="Leadership")
    [hidden] = owner.execute("select id from reports where code = 'PAY'").fetchone()
    with pytest.raises(StoreError, match="no such report"):
        upload.remove_report(owner, "manager", hidden)
    with pytest.raises(StoreError, match="may not"):
        upload.remove_report(owner, "employee", hidden)

    report_id, *_ = add(owner, path, ask=says('["Google"]'))
    upload.remove_report(owner, "manager", report_id)
    for table in ("passages", "words", "vectors", "report_groups"):
        query = psycopg.sql.SQL("select count(*) from {} where report_id = %s")
        count = owner.execute(query.format(psycopg.sql.Identifier(table)), [report_id]).fetchone()
        assert count == (0,)
    assert owner.execute("select count(*) from names").fetchone() == (0,)


def test_the_made_up_samples_load_and_stay_with_their_group(owner, pool):  # noqa: F811
    budget, state, _ = add(owner, SAMPLES / "department-budget.html", "manager", "Finance")
    salary, other_state, _ = add(owner, SAMPLES / "salary-review.html", "admin", "Leadership")
    assert (state, other_state) == ("Ready", "Ready")
    seen = {
        name: {r["id"] for r in Library(pool, name, SETTINGS).reports()} & {budget, salary}
        for name in ("employee", "manager", "admin")
    }
    assert seen == {"employee": set(), "manager": {budget}, "admin": {budget, salary}}
    chosen = Library(pool, "admin", SETTINGS).choose_all()
    assert chosen.codes_named_in("How big is the marketing budget?") == {"MARKETING.BUDGET"}
    for path in SAMPLES.glob("*.html"):
        first_page = read_report(path.name, path.read_bytes())["pages"][0]["blocks"]
        assert any("MADE-UP SAMPLE" in block["text"] for block in first_page)


def test_names_of_hidden_subjects_stay_hidden(owner, pool):  # noqa: F811
    [office] = owner.execute("select office_id from reports where code = 'PAY'").fetchone()
    owner.execute(
        "insert into names select %s, 'pay review', 'PAY', id from groups where name = 'Leadership'",
        [office],
    )
    for name, count in (("employee", 0), ("admin", 1)):
        with Library(pool, name, SETTINGS).connection() as connection:
            rows = connection.execute("select name from names").fetchall()
        assert len(rows) == count


def test_an_upload_cannot_replace_a_report_the_person_cannot_see(owner, tmp_path):  # noqa: F811
    path = annual_report(tmp_path)
    hidden, state, _ = add(owner, path, username="admin", group="Leadership")
    assert state == "Ready"
    _, state, note = add(owner, path, username="manager", group="Everyone")
    assert state == "Needs attention"
    assert "Ask someone who is" in note
    [state] = owner.execute("select state from reports where id = %s", [hidden]).fetchone()
    assert state == "Ready"


def test_an_upload_cannot_quietly_change_who_sees_a_report(owner, pool, tmp_path):  # noqa: F811
    path = annual_report(tmp_path)
    add(owner, path)
    _, state, note = add(owner, path, group="Finance")
    assert state == "Needs attention"
    assert "already loaded for Everyone, and this file is for Finance" in note
    assert "GOOGL" in {r["code"] for r in Library(pool, "employee", SETTINGS).reports()}
    newer = annual_report(tmp_path, sales="351")
    assert add(owner, newer)[1] == "Ready"  # for the same group it does replace it


def test_the_same_file_twice_is_loaded_once(owner, tmp_path):  # noqa: F811
    path, calls = annual_report(tmp_path), []

    def embed(texts, settings):
        calls.append(len(texts))
        return fake_embed(texts, settings)

    first, *_ = add(owner, path, embed=embed)
    assert add(owner, path, embed=embed)[0] == first
    assert len(calls) == 1


def test_an_upload_survives_a_restart(owner, tmp_path):  # noqa: F811
    path = annual_report(tmp_path)
    given = (SETTINGS, "manager", path.name, "Everyone", path.read_bytes())
    report_id, is_new = upload.begin_report(owner, *given)
    assert is_new

    class Stopped(BaseException):
        """As when the server is killed: nothing after it runs."""

    def killed(texts, settings):
        raise Stopped

    with server.owner_connection(SETTINGS) as first:
        with pytest.raises(Stopped):
            upload.load_next(first, SETTINGS, embed=killed)
        # While that server holds the job, another one leaves it alone.
        assert not upload.load_next(owner, SETTINGS, embed=fake_embed, ask=says("[]"))
    for _ in range(50):  # Postgres needs a moment to notice that the first one has gone
        if upload.load_next(owner, SETTINGS, embed=fake_embed, ask=says("[]")):
            break
        time.sleep(0.1)
    states = owner.execute("select state from reports where id = %s", [report_id]).fetchall()
    assert states == [("Ready",)]
    assert owner.execute("select count(*) from uploads").fetchone() == (0,)


def test_a_file_that_stops_the_server_is_given_up_after_a_few_tries(owner, tmp_path):  # noqa: F811
    path = annual_report(tmp_path)
    given = (SETTINGS, "manager", path.name, "Everyone", path.read_bytes())
    report_id, _ = upload.begin_report(owner, *given)
    owner.execute("update uploads set tries = %s, spent = null", [SETTINGS.upload_tries])
    paid = []
    assert upload.load_next(owner, SETTINGS, lambda *given: paid.append(given), fake_embed)
    row = owner.execute("select state, note from reports where id = %s", [report_id]).fetchone()
    assert row[0] == "Needs attention"
    assert "several times" in row[1]
    assert paid == [("manager", "manager", None)]  # what the earlier tries cost is not known


@pytest.mark.parametrize(
    ("error", "tries", "cost"),
    [(KeyRefused("no"), 1, 0), (NotCharged("busy"), 3, 0), (LLMError("slow"), 3, None)],
)
def test_a_failed_upload_costs_only_what_it_may_have_cost(owner, tmp_path, error, tries, cost):  # noqa: F811
    path, tried, paid = annual_report(tmp_path), [], []
    upload.begin_report(owner, SETTINGS, "manager", path.name, "Everyone", path.read_bytes())

    def broken(texts, settings):
        tried.append(1)
        raise error

    pay = lambda *given: paid.append(given[-1])
    while upload.load_next(owner, SETTINGS, pay, broken, says("[]")):
        owner.execute("update uploads set next_try = now()")
    owner.execute("select pg_advisory_unlock_all()")
    assert (len(tried), paid) == (tries, [cost])


def test_a_pdf_becomes_a_report_like_any_other(owner, tmp_path):  # noqa: F811
    path = tmp_path / "policy.pdf"
    table = [(50, 650, "Limit"), (300, 650, "2026"), (50, 636, "Hotel"), (300, 636, "$ 120")]
    path.write_bytes(make_pdf([[(50, 700, "Hotels have a limit."), *table]], "Travel policy 2026"))
    report_id, state, note = add(owner, path)
    assert (state, note) == ("Ready", None)
    found = owner.execute(
        "select kind, text from passages where report_id = %s order by id", [report_id]
    ).fetchall()
    assert [kind for kind, _ in found] == ["text", "table"]
    assert "| Hotel | $120 |" in found[1][1]
    [picture] = owner.execute("select picture from page_pictures").fetchall()
    assert picture[0].startswith(b"\x89PNG")


def test_a_text_file_is_cited_by_its_lines(owner, tmp_path):  # noqa: F811
    path = tmp_path / "policy.txt"
    path.write_text("Travel policy 2026\n\nHotels have a limit of $120 a night.", encoding="utf-8")
    report_id, state, note = add(owner, path)
    assert (state, note) == ("Ready", None)
    [found] = owner.execute(
        "select place, printed_page from passages where report_id = %s", [report_id]
    ).fetchall()
    assert found == ("lines 1 to 3", None)


def test_a_word_file_says_what_was_not_read(owner, tmp_path):  # noqa: F811
    path = tmp_path / "policy.docx"
    picture = p("<w:r><w:drawing><a:blip/></w:drawing></w:r>")
    path.write_bytes(make_docx(p("Travel policy 2026", "Title"), p("Hotels: $120."), picture))
    report_id, state, note = add(owner, path)
    assert (state, note) == (
        "Ready",
        "It has 1 picture or chart. Only the text and tables were read.",
    )
    [found] = owner.execute(
        "select place from passages where report_id = %s", [report_id]
    ).fetchall()
    assert found == ("“Travel policy 2026”",)


def test_a_locked_pdf_says_what_to_do(owner, tmp_path):  # noqa: F811
    path = tmp_path / "locked.pdf"
    path.write_bytes(make_pdf([[(50, 700, "Secret")]], extra=LOCKED))
    _, state, note = add(owner, path)
    assert state == "Needs attention"
    assert "locked with a password" in note
