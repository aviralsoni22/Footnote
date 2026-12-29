"""What a model says about a chart becomes a passage of its page."""

import json

import pytest

from app.charts import ESTIMATES, add_charts, describe
from app.chunks import add_headings
from app.config import Settings
from app.llm import LLMError, Reply
from app.private import mark_pages
from tests.make_pdf import draw, make_pdf
from tests.test_database import database, owner, pool  # noqa: F401, they are fixtures
from tests.test_pdf_charts import BARS
from tests.test_upload import add

SETTINGS = Settings(_env_file=None)
CHART = {
    "title": "Net sales",
    "kind": "bar chart",
    "units": "$ millions",
    "printed": [["2024", "90"], ["2025", "120"], ["2026", "151"]],
    "estimated": [["2023", "70"]],
    "trend": "Sales rise by 61 every year.",
}
PAGE = b"\n".join(
    [
        draw(50, 700, "Net sales grew."),
        draw(105, 395, "90"),
        draw(165, 425, "120"),
        draw(225, 455, "150"),
        BARS,
    ]
)


def looks(*charts, cost=0.0004):
    """A stand-in for the model, which also keeps what it was sent."""

    def ask(instructions, message, **options):
        ask.sent.append(options)
        return Reply(json.dumps({"charts": charts}), "fake", "fake", 1, 1, cost, 0.1)

    ask.sent = []
    return ask


def report(pages):
    return {
        "subject": "Acme",
        "pages": [
            {"index": n, "blocks": [{"type": "text", "text": "90 and 120", "section": "Item 7"}]}
            for n in range(1, pages + 1)
        ],
        "pictures": [f"picture {n}" for n in range(1, pages + 1)],
        "chart_pages": [[n, "90 and 120"] for n in range(1, pages + 1)],
    }


def test_a_value_that_is_not_on_the_page_is_an_estimate():
    text = describe(CHART, "90 120 150")  # the model misread 150 as 151
    assert "Printed on the chart: 2024: 90; 2025: 120\n" in text
    assert f"{ESTIMATES} 2023: 70; 2026: 151" in text
    assert "2026: 151" in describe(CHART, None).split(ESTIMATES)[0]  # a photo cannot be checked


def test_a_narrow_space_in_a_printed_value_does_not_matter():
    chart = {"title": "Profit", "printed": [["2024", "15 704"], ["2025", "14 389"]]}
    assert "2024: 15 704; 2025: 14 389" in describe(chart, "15704 14 389").split(ESTIMATES)[0]


def test_each_chart_goes_to_its_own_page():
    made, ask = report(2), looks(CHART, CHART)
    assert add_charts(made, SETTINGS, ask) == ""
    assert [b["type"] for b in made["pages"][1]["blocks"]] == ["text", "chart", "chart"]
    assert made["pages"][1]["blocks"][1]["section"] == "Item 7"
    assert ask.sent[1]["picture"] == "picture 2"
    assert ask.sent[1]["model"] == SETTINGS.chart_model


def test_the_loose_labels_of_a_chart_do_not_stay_as_text():
    # As text, "120" would count as a checked figure, although only the chart gives its year.
    made = report(1)
    made["pages"][0]["blocks"] += [
        {"type": "text", "text": text, "section": None} for text in ("120 90", "2024 2025", "77")
    ]
    add_charts(made, SETTINGS, looks(CHART))
    texts = [b["text"] for b in made["pages"][0]["blocks"] if b["type"] == "text"]
    assert texts == ["90 and 120", "77"]  # with a word beside it, or not in the chart


def test_the_limits_on_pages_and_cost():
    ask = looks(CHART)
    note = add_charts(report(5), SETTINGS.model_copy(update={"chart_pages": 2}), ask)
    assert len(ask.sent) == 2 and "Charts on 3 more pages were not read" in note
    ask = looks(CHART, cost=0.015)
    assert "3 more pages" in add_charts(report(5), SETTINGS, ask)
    assert len(ask.sent) == 2


@pytest.mark.parametrize("reply", ["no JSON", "[]", '{"charts": 3}', LLMError("away")])
def test_a_chart_that_cannot_be_read_does_not_stop_the_report(reply):
    def ask(*given, **options):
        if isinstance(reply, LLMError):
            raise reply
        return Reply(reply, "fake", "fake", 1, 1, 0.0, 0.1)

    made = report(1)
    assert add_charts(made, SETTINGS, ask) == "Charts on 1 pages could not be read."
    assert len(made["pages"][0]["blocks"]) == 1


def test_a_strange_reply_is_cut_to_one_line_for_each_part():
    text = describe(
        {"title": "A\n| B |\n" + "x" * 900, "printed": [["a"], "b", ["c", {"d": 1}]]}, None
    )
    assert len(text.splitlines()) == 1 and len(text) < 250


def test_a_chart_is_saved_as_a_passage_of_its_page(owner, tmp_path):  # noqa: F811
    path = tmp_path / "sales.pdf"
    path.write_bytes(make_pdf([PAGE], "Sales report 2026"))
    report_id, state, note = add(owner, path, ask=looks(CHART))
    assert (state, note) == ("Ready", None)
    kind, text, page = owner.execute(
        "select kind, text, page_index from passages where report_id = %s order by id desc limit 1",
        [report_id],
    ).fetchone()
    assert (kind, page) == ("chart", 1)
    assert "describes it: Net sales, bar chart" in text and "2024: 90; 2025: 120" in text
    assert (
        owner.execute("select count(*) from vectors where report_id = %s", [report_id]).fetchone()[
            0
        ]
        >= 2
    )


def test_a_new_version_keeps_the_mark_of_a_private_page_with_a_chart(owner, tmp_path):  # noqa: F811
    def upload(name, *charts):
        path = tmp_path / name
        words = draw(50, 700, name)  # so that it is not the same file again
        path.write_bytes(make_pdf([PAGE, words], "Sales report 2026"))
        return add(owner, path, "admin", "Finance", ask=looks(*charts))

    report_id, *_ = upload("first.pdf", CHART)
    [admin] = owner.execute("select id from users where username = 'admin'").fetchone()
    mark_pages(owner, admin, report_id, 1, 1, "Leadership")
    # The model uses other words the second time. The page itself is the same, so it stays private.
    report_id, state, note = upload("second.pdf", CHART | {"trend": "Up."})
    assert (state, note) == ("Ready", None)
    groups = owner.execute(
        "select distinct page_index, name from passages join groups on groups.id = group_id "
        "where report_id = %s order by page_index",
        [report_id],
    ).fetchall()
    assert groups == [(1, "Leadership"), (2, "Finance")]


def test_a_chart_does_not_part_a_table_that_goes_on_overleaf():
    def table(text, section=None):
        return {"type": "table", "text": text, "note": None, "section": section}

    first = table("| Item | 2026 |\n| --- | --- |\n| Rent | 10 |")
    second = table("|  |  |\n| --- | --- |\n| Power | 20 |")
    blocks = [first, {"type": "chart", "text": "Chart: Costs", "section": None}, second]
    add_headings(blocks)
    assert second["text"].startswith("| Item | 2026 |")
