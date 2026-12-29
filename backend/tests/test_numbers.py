from decimal import Decimal

import pytest

from app.ask import check_answer
from app.calculator import CalculationError, calculate
from app.numbers import decimal_mark, numbers_in, printed_numbers, read_number
from app.search import SearchIndex


@pytest.mark.parametrize(
    ("text", "mark"),
    [
        ("Sales were 1,234.5 and 2,000", "."),
        ("Umsatz 1.234,5 und 2.000", ","),
        ("Umsatz 1.234.567", ","),
        ("Up 12.5%", "."),
        ("Plus 12,5 %", ","),
        ("0,125 per share", ","),
        ("Sales were 1,234", ""),  # one thousand, or just over one
        ("Sales 1,234 on 31.12.2026", ""),
        ("Up 12.5% in one place and 12,5% in another", ""),
        ("1.234,5 and 2.345,6, as section 3.2 and section 4.1 say", ","),
        ("No numbers", ""),
    ],
)
def test_the_report_shows_which_mark_it_uses(text, mark):
    assert decimal_mark([text]) == mark


@pytest.mark.parametrize(
    ("printed", "mark", "value"),
    [
        ("1,234.56", ".", "1234.56"),
        ("1.234,56", ",", "1234.56"),
        ("1.234", ",", "1234"),
        ("1.234", ".", "1.234"),
        ("1.234", "", None),
        ("1.234,56", "", "1234.56"),  # clear by itself
        ("12,5", "", "12.5"),
        ("2026", "", "2026"),
        ("12,5", ".", None),  # does not fit how the report prints numbers
        ("31.12.2026", ".", None),
    ],
)
def test_reading_a_number(printed, mark, value):
    assert read_number(printed, mark) == (value and Decimal(value))


def test_a_date_counts_as_three_numbers():
    assert numbers_in("31.12.2026", ",") == {31, 12, 2026}


def passage(text):
    chunk = {"code": "NORD", "subject": "Nordwerk AG", "year": 2026, "period": "2026"}
    chunk |= {"id": "NORD-2026-1-1", "report_type": "Report", "text": text}
    return SearchIndex([chunk]).chunks


TABLE = "(in Mio. €)\n|  | 2026 | 2025 |\n| --- | --- | --- |\n| Umsatz | €1.250 | €1.000 |"
GERMAN = passage(f"{TABLE}\n| Marge | 12,5 % | 10,5 % |")
UNCLEAR = passage(TABLE)


def figures(*values):
    given = {"label": "sales", "unit": "€", "id": "NORD-2026-1-1"}
    return [
        given | {"value": v, "period": y} for v, y in zip(values, ("2026", "2025"), strict=True)
    ]


@pytest.mark.parametrize("values", [("1.250", "1.000"), ("1,250", "1,000"), ("1250", "1000")])
def test_a_sum_uses_the_reports_own_marks(values):
    """Whether the model copies the number or writes it the English way."""
    assert calculate("difference", figures(*values), GERMAN).value == 250


def test_an_unclear_number_is_not_guessed():
    with pytest.raises(CalculationError, match="does not show clearly how to read 1.250"):
        calculate("difference", figures("1.250", "1.000"), UNCLEAR)


@pytest.mark.parametrize("printed", ["1 234,5", "1'234,5"])
def test_half_a_number_is_never_used(printed):
    chunks = passage(f"Umsatz {printed} in 2026, 100,5 in 2025")
    with pytest.raises(CalculationError, match="not printed"):
        calculate("difference", figures("234,5", "100,5"), chunks)


@pytest.mark.parametrize(
    ("claim", "is_right"),
    [("1.250", True), ("1,250", True), ("1250", True), ("12.5", True), ("12,5", True)]
    + [("125", False), ("1.25", False), ("1,3", False)],
)
def test_an_answer_is_checked_in_the_reports_own_marks(claim, is_right):
    _, warnings = check_answer(f"It was {claim} [NORD-2026-1-1].", GERMAN)
    assert (warnings == []) is is_right


@pytest.mark.parametrize(
    ("text", "clear", "unclear"),
    [
        ("| Sales | 12 433 | 11 980 |", {12433, 11980}, 0),  # never over the border of a column
        ("Sales were 8 696 million", {8696}, 0),
        ("Sales were 8\u202f696", {8696}, 0),
        ("Umsatz 8 696,5 Mio. €", {Decimal("8696.5")}, 0),
        ("Sales of CHF 1'234", {1234}, 0),
        ("Sales 450 230", set(), 3),  # one number, or two years
        ("Sales 12 433 11 980 in all", set(), 6),
        ("Up from 1,250 to 450 230 people", {1250, 450, 230}, 0),  # commas part thousands here
        ("In 2026 450 people left", {2026, 450}, 0),
    ],
)
def test_thousands_parted_by_a_space(text, clear, unclear):
    found, not_clear = printed_numbers(text, ".")
    assert (set(found.values()), len(not_clear)) == (clear, unclear)


@pytest.mark.parametrize(
    ("answer", "warning"),
    [
        ("Sales were 8 696", ""),
        ("Sales were 8,696", ""),
        ("Sales were 9 696", "gives 9 696, which is not in the cited sources"),
        ("Sales were 696", "gives 696, which is not in the cited sources"),
        ("Costs were 450 230", "gives 450 230, which is perhaps two numbers on the cited page"),
        ("Costs were 450", "gives 450, which is perhaps two numbers on the cited page"),
    ],
)
def test_half_of_a_number_is_never_checked(answer, warning):
    text = "Costs 450 230\n|  | 2026 | 2025 |\n| --- | --- | --- |\n| Sales | 8 696 | 9 449 |"
    _, warnings = check_answer(f"{answer} [NORD-2026-1-1].", passage(text))
    assert warnings == [warning] * bool(warning)
