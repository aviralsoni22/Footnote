"""Every operation and refusal. The expected results were worked out by hand, not by the app."""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app import search
from app.ask import answer_question, show
from app.calculator import CalculationError, about, calculate, check_figure, read_request
from app.llm import Reply

BASE = {"subject": "Acme Inc.", "code": "ACME", "year": 2026, "section": "Item 7"}
BASE |= {"period": "2026", "report_type": "10-K", "decimal_mark": "."}
TABLE = BASE | {
    "id": "ACME-2026-10-1",
    "page_index": 10,
    "printed_page": 8,
    "text": """Acme Inc. (ACME), fiscal year 2026, Item 7
(In millions)
|  | 2026 | 2025 | 2023 |
| --- | --- | --- | --- |
| Revenue | $1,200 | $1,000 | $800 |
| Costs | 900 | 800 | 700 |
| Capital spending | (300) | (200) | (100) |
| Other income | (50) | 40 | 0 |
| Gross margin | 25.0% | 20.0% | 12.5% |""",
}
PROSE = BASE | {
    "id": "ACME-2026-11-1",
    "page_index": 11,
    "printed_page": None,
    "text": "Acme Inc. (ACME), fiscal year 2026, Item 7\nWe returned $1.5 billion in 2026.\n"
    "We employ 6,000 people.",
}
OTHER = TABLE | {"id": "BETA-2026-1-1", "subject": "Beta Corp", "code": "BETA"}
EXACT = PROSE | {"id": "ACME-2026-11-2", "text": "We returned $1.500 billion in 2026."}
CHUNKS = [TABLE, PROSE, OTHER, EXACT]


def figure(value, period="2026", label="revenue", unit="$ millions", source=TABLE):
    return {
        "label": label,
        "value": value,
        "unit": unit,
        "period": period,
        "id": source["id"],
    }


REVENUE = figure("1,200")
BEFORE = figure("$1,000", "fiscal 2025")
MARGIN = figure("25.0%", label="gross margin", unit="%")
OLD_MARGIN = figure("20.0", "2025", "gross margin", "percent")


@pytest.mark.parametrize(
    ("operation", "figures", "value", "says"),
    [
        ("growth", [REVENUE, BEFORE], "20.0", "Acme Inc. revenue rose 20.0%, from $1,000 million"),
        ("growth", [BEFORE, REVENUE], "20.0", "in 2025 to $1,200 million in 2026"),
        # (1200 / 800) ** (1 / 3) - 1 = 14.47%
        ("annual_growth", [figure("800", "2023"), REVENUE], "14.5", "a year on average"),
        ("difference", [REVENUE, BEFORE], "200", "is $200 million higher than"),
        ("difference", [OLD_MARGIN, MARGIN], "-5", "is 5 percentage points lower than"),
        ("share", [figure("900", label="costs"), REVENUE], "75.0", "is 75.0% of"),
        ("ratio", [REVENUE, figure("900", label="costs")], "1.33", "is 1.33 times costs"),
        # A part of a whole is also given as a percentage: 0.75 times
        (
            "ratio",
            [figure("900", label="costs"), REVENUE],
            "0.75",
            "is 0.75 times (75.00%) revenue",
        ),
        ("sum", [REVENUE, BEFORE, figure("800", "2023")], "3000", "is $3,000 million"),
        ("average", [REVENUE, BEFORE, figure("900", label="costs")], "1033.33", "$1,033.33 mill"),
        ("average", [MARGIN, OLD_MARGIN], "22.5", "is 22.5%"),
        # Different scales, equally exact: 1.500 billion less 1,200 million is 0.3 billion
        (
            "difference",
            [figure("1.500", "", "returns", "$ billion", EXACT), REVENUE],
            "0.3",
            "$0.3 billion higher",
        ),
        # Brackets are negatives. Two of them are compared by size.
        (
            "growth",
            [figure("(300)", label="spending"), figure("200", "2025", "spending")],
            "50.0",
            "rose 50.0%",
        ),
        (
            "difference",
            [figure("40", "2025", "other income"), figure("(50)", label="other income")],
            "90",
            "$90 million higher",
        ),
    ],
)
def test_operations(operation, figures, value, says):
    result = calculate(operation, figures, CHUNKS)
    assert result.value == Decimal(value)
    assert says in result.sentence
    assert result.warnings == []


@pytest.mark.parametrize(
    ("subject", "label", "name"),
    [
        ("MICROSOFT CORPORATION", "Microsoft total assets", "MICROSOFT CORPORATION total assets"),
        ("COCA COLA CO", "Coca-Cola inventories", "COCA COLA CO inventories"),
        ("Acme Inc.", "Acme Inc.'s costs", "Acme Inc. costs"),
        ("Acme Inc.", "the Acme costs", "Acme Inc. costs"),
        # Nothing is dropped unless the whole name is there
        ("General Motors Co", "General expenses", "General Motors Co General expenses"),
        ("Acme Inc.", "Acmeville costs", "Acme Inc. Acmeville costs"),
        ("Acme Inc.", "income of Acme", "Acme Inc. income of Acme"),
        ("Acme Inc.", "Acme", "Acme Inc. Acme"),
        ("Company", "Company costs", "Company Company costs"),
    ],
)
def test_a_subject_is_named_once(subject, label, name):
    assert about(subject, label) == name


def test_a_shared_subject_is_said_once_and_others_never_dropped():
    other = TABLE | {"id": "OTHER", "subject": "Acme Inc. Holdings"}
    theirs = figure("900", label="costs", source=other)
    one = calculate("ratio", [REVENUE, figure("900", label="costs")], [TABLE]).sentence
    two = calculate("ratio", [REVENUE, theirs], [TABLE, other]).sentence
    assert (one.count("Acme Inc."), two.count("Acme Inc. Holdings costs")) == (1, 1)


def test_taking_away_says_minus():
    text = (
        "| $ millions | 2026 |\n|---|---|\n| Cash in | 900 |\n| Equipment | (250) |\n| Tax | (50) |"
    )
    chunk = TABLE | {"text": text}
    cash, equipment = figure("900", label="cash in"), figure("(250)", label="equipment")
    tax = figure("(50)", label="tax")
    result = calculate("sum", [equipment, cash, tax], [chunk])
    assert result.value == 600
    assert result.formula == "900 - 250 - 50 = 600"
    assert result.sentence == (
        "Acme Inc. cash in (2026), $900 million, minus equipment (2026), $250 million, "
        "minus tax (2026), $50 million, is $600 million."
    )


def test_halves_round_up_once_at_the_end():
    text = TABLE["text"].replace("$1,200", "$1,002.5").replace("$1,000", "$1,000.0")
    chunk = TABLE | {"text": text}
    result = calculate("growth", [figure("1,002.5"), figure("1,000.0", "2025")], [chunk])
    assert result.value == Decimal("0.3")  # exactly 0.25


@pytest.mark.parametrize(
    ("operation", "figures", "reason"),
    [
        ("power", [REVENUE, BEFORE], "not an operation"),
        (["growth"], [REVENUE, BEFORE], "not an operation"),
        ("growth", [REVENUE], "needs 2 figures"),
        ("growth", None, "needs 2 figures"),
        ("growth", ["x", "y"], "not described properly"),
        ("growth", [figure("1,201"), BEFORE], "1,201 is not printed"),
        ("growth", [figure("200"), BEFORE], "printed under 2025, not 2026"),
        ("growth", [figure("1,000"), BEFORE], "printed under 2025, not 2026"),
        ("growth", [REVENUE, REVENUE], "same figure is used twice"),
        ("growth", [REVENUE, figure("900", label="costs")], "both figures are for 2026"),
        ("growth", [REVENUE, figure("1,000", "last year")], "needs the year"),
        ("growth", [REVENUE, figure("1,000", "2025", source=OTHER)], "different subjects"),
        ("growth", [figure("(50)", label="other"), figure("40", "2025", "other")], "no clear"),
        ("growth", [figure("(50)", label="other"), figure("0", "2023", "other")], "no clear"),
        ("growth", [MARGIN, OLD_MARGIN], "percentage points"),
        ("annual_growth", [REVENUE, BEFORE], "two years apart"),
        ("share", [REVENUE, figure("0", "2023", "other")], "dividing by zero"),
        ("sum", [REVENUE, MARGIN], "cannot be combined"),
        ("sum", [MARGIN, OLD_MARGIN], "not meaningful"),
        ("sum", [figure("25.0", label="margin"), REVENUE], "is a percentage"),
        ("sum", [REVENUE, figure("(1,000)", "2025")], "not printed as a negative"),
        ("sum", [REVENUE, figure("1,000", "2025", unit="$ billions")], "does not say"),
        ("sum", [REVENUE, figure("1,000 of 1,200")], "exactly one number"),
        ("sum", [REVENUE, BEFORE | {"id": "ACME-2026-99-9"}], "not retrieved"),
    ],
)
def test_refusals(operation, figures, reason):
    with pytest.raises(CalculationError, match=reason):
        calculate(operation, figures, CHUNKS)


# Coca-Cola prints the same dividends in brackets in one place and without them in another.
DIVIDENDS = TABLE | {
    "id": "ACME-2026-12-1",
    "text": "(In millions)\n|  | 2026 | 2025 | 2024 |\n| --- | --- | --- | --- |\n"
    "| Cash from operations | 9,000 | 8,000 | 7,000 |\n"
    "| Dividends | (8,779) | (8,359) | (7,951) |\n| Total paid | (9,000) | (8,500) | (8,000) |",
}
PAID = PROSE | {"id": "ACME-2026-13-1", "text": "Dividends paid (in millions) in 2026: $8,779"}


def paid(value, year="2026", label="dividends paid", source=DIVIDENDS):
    return figure(value, year, label, source=source)


@pytest.mark.parametrize("operation", ["sum", "average", "difference"])
def test_brackets_in_one_place_and_not_in_another_are_refused(operation):
    figures = [paid("(7,951)", "2024"), paid("8,779", source=PAID)]
    with pytest.raises(CalculationError, match="brackets"):
        calculate(operation, figures, [DIVIDENDS, PAID])


def test_brackets_within_one_table():
    chunks = [DIVIDENDS]
    all_three = [paid("(7,951)", "2024"), paid("(8,359)", "2025"), paid("(8,779)")]
    assert calculate("sum", all_three, chunks).value == Decimal(25089)
    cash = paid("9,000", label="cash from operations")
    # Cash left after dividends: adding the bracketed figure is right, subtracting it is not.
    assert calculate("sum", [cash, paid("(8,779)")], chunks).value == Decimal(221)
    with pytest.raises(CalculationError, match="subtracting could add it"):
        calculate("difference", [cash, paid("(8,779)")], chunks)
    assert "minus sign" in calculate("share", [paid("(8,779)"), cash], chunks).warnings[0]


def test_only_payments_in_a_cash_flow_statement_lose_their_brackets():
    text = (
        "(In millions)\n|  | 2026 |\n| --- | --- |\n| Dividends paid | (300) |\n"
        "| Net cash used in operations | (500) |\n| Equity income, net of dividends | (80) |\n| Proceeds from sales, net of payments | (70) |"
    )
    flows = TABLE | {"id": "ACME-2026-14-1", "text": text, "statement": "cash flow statement"}
    chunks = [flows, TABLE]

    def share(value, source=flows):
        return calculate("share", [figure(value, source=source), REVENUE], chunks)

    assert share("(300)").value == Decimal("25.0")
    assert share("(300)").warnings == []
    assert "money paid out" in share("(300)").notes[0]
    for value in ("(500)", "(70)", "(80)"):  # money really going the other way keeps its sign
        assert share(value).value < 0
        assert "minus sign" in share(value).warnings[0]
    # The same row in a table that is not known to be a cash flow statement
    assert "minus sign" in share("(300)", TABLE).warnings[0]


def test_rounded_figures_and_double_counting_are_warned_about():
    rounded = figure("1.5", "", "returns", "$ billion", PROSE)
    assert "approximate" in calculate("difference", [rounded, REVENUE], CHUNKS).warnings[0]
    parts = [paid("(8,779)"), paid("(9,000)", label="total paid")]
    assert "counted twice" in calculate("sum", parts, [DIVIDENDS]).warnings[0]


def test_doubts_are_shown():
    people = figure("6,000", label="staff", unit="people", source=PROSE)
    result = calculate("ratio", [REVENUE, people], CHUNKS)
    assert "6,000 for 2026, but we could not confirm the year" in result.warnings[0]
    assert "mixes amounts of money" in result.warnings[1]


@pytest.mark.parametrize(
    ("given", "warning"),
    [
        (figure("$1.5", unit="$ billion", source=PROSE), "we could not confirm the year"),
        (figure("1,200", unit="$"), "without a unit, but its page counts in millions"),
        (figure("1,200", period=""), "without saying for which year"),
        (figure("1,200"), None),
        (figure("25.0%", unit="%"), None),
    ],
)
def test_a_year_or_unit_that_was_not_confirmed_is_a_warning(given, warning):
    _, warnings = check_figure(given, {chunk["id"]: chunk for chunk in CHUNKS})
    assert len(warnings) == bool(warning)
    assert not warning or warning in warnings[0]
    rows = calculate("growth", [REVENUE, figure("800", "2025", "costs")], CHUNKS)
    assert "two different rows" in rows.warnings[0]
    years = calculate("share", [figure("900", label="costs"), BEFORE], CHUNKS)
    assert "different years" in years.warnings[0]


# ---------- Through the whole answer, with a stand-in for the model ----------


def answer(text):
    index = SimpleNamespace(passages=lambda question: CHUNKS)
    return answer_question("Q", index, lambda *_: Reply(text, "fake", "fake", 1, 1, 0.001, 0.1))


def request(*calculations):
    wanted = [{"operation": name, "figures": figures} for name, figures in calculations]
    return json.dumps({"calculations": wanted})


def test_answer_shows_result_working_and_pages():
    found = answer(f"```json\n{request(('growth', [REVENUE, BEFORE]))}\n```")
    assert found.warnings == []
    assert found.sources == [TABLE]
    assert found.reply.text.endswith("[ACME-2026-10-1]")
    output = show(found)
    assert "(1,200 - 1,000) / 1,000 = 20.0%" in output
    assert '1,200: Acme Inc. revenue (2026), page 8, row "Revenue"' in output


def test_one_refused_calculation_does_not_hide_the_other():
    bad = ("growth", [figure("9,999"), BEFORE])
    found = answer(request(("sum", [REVENUE, BEFORE]), bad))
    assert "$2,200 million" in found.reply.text
    assert "9,999 is not printed" in found.warnings[0]
    assert "WARNING" in show(found)


@pytest.mark.parametrize("text", ['{"calculations": [', '{"calculations": []}', '"calculations"'])
def test_an_unreadable_request_gives_a_warning_not_a_crash(text):
    found = answer(text)
    assert found.warnings
    assert found.sources == []


def test_ordinary_answers_are_not_touched():
    text = "Revenue was $1,200 million [ACME-2026-10-1]."
    assert read_request(text) is None
    found = answer(text)
    assert (found.reply.text, found.calculations, found.warnings) == (text, [], [])


# ---------- Real reports ----------

REAL = [  # worked out by hand from the raw reports
    ("growth", "AAPL", "Total net sales", [("478,834", 2026), ("416,161", 2025)], "15.1"),
    ("annual_growth", "MSFT", "Net income", [("133,749", 2026), ("88,136", 2024)], "23.2"),
    ("difference", "NVDA", "Net income", [("120,067", 2026), ("72,880", 2025)], "47187"),
    ("share", "WMT", "Operating income", [("29,825", 2026), ("706,413", 2026)], "4.2"),
    ("average", "KO", "Net Operating Revenues", [("47,941", 2025), ("47,061", 2024)], "47501"),
]


@pytest.mark.parametrize(("operation", "code", "row", "figures", "value"), REAL)
def test_real_figures(operation, code, row, figures, value):
    path = search.INDEX / "chunks.json"
    if not path.exists():
        pytest.skip("no index on this computer")
    chunks = search.SearchIndex(json.loads(path.read_text(encoding="utf-8"))).chunks
    chunk = next(
        c for c in chunks
        if c["code"] == code and c["kind"] == "table" and "million" in c["text"].lower()
        and f"| {row}".lower() in c["text"].lower() and all(v in c["text"] for v, _ in figures)
    )  # fmt: skip
    given = [figure(v, str(year), row, source=chunk) for v, year in figures]
    result = calculate(operation, given, chunks)
    assert result.value == Decimal(value)
    assert result.warnings == []
    assert result.notes == []
