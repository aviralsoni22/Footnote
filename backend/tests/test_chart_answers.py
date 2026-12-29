"""An answer that uses a chart: an estimate never passes for a figure that was checked."""

import pytest

from app.ask import check_answer, make_message
from app.calculator import CalculationError, calculate
from app.charts import describe
from app.llm import Reply
from app.server import Answer, proved_figures
from tests.test_charts import CHART


def passage(**more):
    return {
        "id": "ACME-2026-1-2", "kind": "chart", "report_type": "Report", "decimal_mark": ".",
        "text": describe(CHART, "90 120 150"),
    } | more  # fmt: skip


@pytest.mark.parametrize(
    ("answer", "warnings"),
    [
        ("Net sales were 120 [ACME-2026-1-2].", []),
        (
            "Net sales were about 70 [ACME-2026-1-2].",
            ["gives 70, which is only an estimate from a chart"],
        ),
        ("They rose by 61 [ACME-2026-1-2].", ["gives 61, which is only an estimate from a chart"]),
        ("They were 99 [ACME-2026-1-2].", ["gives 99, which is not in the cited sources"]),
    ],
)
def test_an_estimate_is_never_a_checked_figure(answer, warnings):
    assert check_answer(answer, [passage()])[1] == warnings


def test_a_figure_that_is_also_in_a_table_is_a_checked_figure():
    table = passage(id="ACME-2026-1-1", kind="table", text="| 2023 | 70 |")
    answer = "Net sales were 70 [ACME-2026-1-1, ACME-2026-1-2]."
    assert check_answer(answer, [passage(), table])[1] == []
    assert check_answer(answer, [table, passage()])[1] == []


def test_a_chart_is_not_used_in_sums():
    figures = [
        {"label": "sales", "value": v, "period": y, "id": "ACME-2026-1-2"}
        for v, y in (("120", "2025"), ("90", "2024"))
    ]
    with pytest.raises(CalculationError, match="read from a chart"):
        calculate("growth", figures, [passage()])


def test_the_model_is_told_that_a_table_goes_first():
    assert "use that one" in make_message("Sales?", [passage()])
    assert "use that one" not in make_message("Sales?", [passage(kind="table")])


def test_the_page_marks_no_figure_from_a_chart_as_checked():
    reply = Reply("Net sales were 120 [ACME-2026-1-2].", "fake", "fake", 1, 1, 0.0, 0.1)
    assert proved_figures(Answer(reply, False, [passage(kind="table")], [])) == ["120"]
    assert proved_figures(Answer(reply, False, [passage()], [])) == []
