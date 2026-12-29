"""Do the maths for an answer. The model only picks the operation and the figures.

`calculate` is separate from the rest of the app so other tools can use it. Before any maths, it
checks each figure against the passage it is said to come from, and refuses if one is not there.
Rounding happens once, at the end, with halves rounded up: percentages to 1 decimal place, and
everything else to 2 at most.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal

from app.charts import is_chart
from app.numbers import read_number, split_numbers
from app.rules import (
    CURRENCY_SIGN,
    NAME_ENDING,
    SCALES,
    STATEMENTS,
    UNITS_NOTE,
    currencies_printed,
    currency_in,
    says_scale,
)

OPERATIONS = {  # name: (fewest figures, most figures)
    "growth": (2, 2),
    "annual_growth": (2, 2),
    "difference": (2, 2),
    "share": (2, 2),
    "ratio": (2, 2),
    "sum": (2, 12),
    "average": (2, 12),
}
MOST_CALCULATIONS = 5
PRINTED = re.compile(
    rf"(?P<open>\()?(?:{CURRENCY_SIGN})?\s?(?P<minus>(?<!\w)[-\u2212])?(?:{CURRENCY_SIGN})?"
    r"(?P<digits>\d+(?:[.,]\d+)*)(?P<close>\))?\s?(?P<percent>%)?"
)
SIZES = "The figures are printed as negatives, so this uses their sizes."
YEAR = re.compile(r"\b(?:19|20)\d\d\b")


class CalculationError(Exception):
    """The calculation was refused. The message is safe to show."""


def about(subject: str, label: str) -> str:
    """Such as "Acme Inc. total assets", also when the label itself says "Acme total assets"."""
    name = r"[\W_]+".join(re.findall(r"[^\W_]+", NAME_ENDING.sub("", subject)))
    repeated = rf"(?:the )?{name}\b(?:[\s,]*{NAME_ENDING.pattern})*(?:['’]s)?\s+"
    return f"{subject} {re.sub(rf'^{repeated}', '', label, flags=re.IGNORECASE) if name else label}"


def names_of(figures: list[Figure]) -> list[str]:
    """Each figure's name. A subject they all share is said once."""
    names, shared = [figure.name for figure in figures], f"{figures[0].chunk['subject']} "
    one_subject = len({figure.chunk["subject"] for figure in figures}) == 1
    if one_subject and all(name.startswith(shared) for name in names):
        names[1:] = [name.removeprefix(shared) for name in names[1:]]
    return names


@dataclass
class Figure:
    label: str
    value: Decimal  # as printed, negative if printed in brackets
    scale: str  # "" or a scale in rules.json, such as "million"
    percent: bool
    currency: str  # "" if it is not money
    year: int | None
    chunk: dict
    rows: set[str]  # names of the table rows it was found in
    result: Result | None = None  # set when this is an earlier result, not a printed figure

    @property
    def amount(self) -> Decimal:
        return self.value * SCALES.get(self.scale, 1)

    @property
    def name(self) -> str:
        when = f" ({self.year})" if self.year else ""
        if not self.result:
            return f"{about(self.chunk['subject'], self.label)}{when}"
        subjects = {chunk["subject"] for chunk in self.result.sources}
        what = about(subjects.pop(), self.label) if len(subjects) == 1 else self.label
        return f"{what}{when} [{self.result.id}]"


@dataclass
class Result:
    sentence: str
    formula: str
    value: Decimal  # rounded
    unit: str
    figures: list[Figure]
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    exact: Decimal = Decimal(0)  # before rounding, for use in a later calculation
    id: str = ""  # such as R1, when a later calculation may use it

    @property
    def sources(self) -> list[dict]:
        """Every passage behind this result, including those behind earlier results."""
        found = {}
        for figure in self.figures:
            for chunk in figure.result.sources if figure.result else [figure.chunk]:
                found[chunk["id"]] = chunk
        return list(found.values())


# ---------- Reading what the model asked for ----------


def read_request(text: str) -> list[dict] | None:
    """The calculations a reply asks for, or None if it is an ordinary answer."""
    if '"calculations"' not in text:
        return None
    try:
        request, _ = json.JSONDecoder().raw_decode(text[text.index("{") :])
        wanted = request["calculations"]
    except (ValueError, KeyError, TypeError) as error:
        raise CalculationError("the model's request could not be read") from error
    if not isinstance(wanted, list) or not 0 < len(wanted) <= MOST_CALCULATIONS:
        raise CalculationError(f"the model must ask for 1 to {MOST_CALCULATIONS} calculations")
    return wanted


# ---------- Checking a figure against its passage ----------


def places_printed(asked: str, text: str, mark: str) -> list[dict]:
    """Every place a number is printed, with its sign, its row and the years it sits under.

    The model may write 1234 or 1,234 for a number the report prints as 1.234. What the report
    prints comes first, so the same digits always mean what they mean in that report.
    """
    found, heading, previous = [], [], ""
    printed_so = any(match["digits"] == asked for match in PRINTED.finditer(text))
    wanted = read_number(asked, mark if printed_so else ".")
    if wanted is None:
        raise CalculationError(
            f"the report does not show clearly how to read {asked}, so it was not checked"
        )
    for line in text.splitlines():
        table = line.startswith("|")
        if table and not previous.startswith("|"):
            heading = cells(line)
        previous = line
        parts = cells(line) if table else [line]
        for column, part in enumerate(parts):
            halves = split_numbers(part, text, mark)
            for match in PRINTED.finditer(part):
                if read_number(match["digits"], mark) != wanted:
                    continue
                if any(
                    start < match.end("digits") and match.start("digits") < end
                    for start, end in halves
                ):
                    continue
                above = heading[column] if table and column < len(heading) else ""
                years = YEAR.findall(above) or (YEAR.findall(parts[0]) if table else [])
                found.append(
                    {
                        "value": wanted,
                        "negative": bool(match["minus"] or (match["open"] and match["close"])),
                        "percent": bool(match["percent"]),
                        "years": {int(year) for year in years},
                        "row": parts[0] if table and column else None,
                    }
                )
    return found


def cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def check_figure(given: dict, chunks: dict[str, dict]) -> tuple[Figure, list[str]]:
    """Return the figure as the passage prints it, and a warning for anything not confirmed."""
    if not isinstance(given, dict):
        raise CalculationError("a figure was not described properly")
    label, printed, unit, period, chunk_id = (
        " ".join(re.sub(r"[\[\]{}<>|]", " ", str(given.get(key) or "")).split())[:120]
        for key in ("label", "value", "unit", "period", "id")
    )
    label = label or "figure"
    chunk = chunks.get(chunk_id)
    if not chunk:
        raise CalculationError(f"{label} is said to come from a passage that was not retrieved")
    if is_chart(chunk):
        raise CalculationError(f"{label} was read from a chart, which is not exact enough")
    numbers = list(PRINTED.finditer(printed))
    if len(numbers) != 1:
        raise CalculationError(f"{label} needs exactly one number, not '{printed}'")
    asked = numbers[0]
    text = chunk["text"]
    places = places_printed(asked["digits"], text, chunk.get("decimal_mark", ""))
    if not places:
        raise CalculationError(f"{asked['digits']} is not printed in {chunk_id}")
    digits = places[0]["value"]

    warnings = []
    years = {int(year) for year in YEAR.findall(period)}
    if len(years) > 1:
        raise CalculationError(f"{label} names more than one year: {period}")
    year = min(years, default=None)
    dated = [place for place in places if place["years"]]
    if year and dated:
        right = [place for place in dated if year in place["years"]]
        if not right and len(dated) == len(places):
            under = sorted({y for place in dated for y in place["years"]})
            raise CalculationError(
                f"{asked['digits']} is printed under {', '.join(map(str, under))}, not {year}"
            )
        places = right or [place for place in places if not place["years"]]
    if year and not any(year in place["years"] for place in places):
        warnings.append(
            f"uses {asked['digits']} for {year}, but we could not confirm the year on its page"
        )
    if dated and not year:
        warnings.append(f"uses {asked['digits']} without saying for which year")

    # The passage decides the sign. The model only chooses when both are printed.
    signs = {place["negative"] for place in places}
    asked_negative = bool(asked["minus"] or (asked["open"] and asked["close"]))
    negative = asked_negative if len(signs) == 2 else signs.pop()
    if asked_negative and not negative:
        raise CalculationError(f"{asked['digits']} is not printed as a negative in {chunk_id}")

    places = [place for place in places if place["negative"] == negative]

    says_percent = bool(asked["percent"] or re.search(r"%|percent", unit, re.IGNORECASE))
    percents = {place["percent"] for place in places}
    if percents == {True} and not says_percent:
        raise CalculationError(f"{asked['digits']} is a percentage, not an amount")
    if says_percent and True not in percents and not re.search(r"%|percent", text, re.IGNORECASE):
        raise CalculationError(f"{asked['digits']} is not printed as a percentage")

    words = f"{unit} {printed}".lower()
    scale = next((name for name in SCALES if says_scale(f"{unit} {printed}", name)), "")
    if scale and not says_scale(text, scale):
        raise CalculationError(f"{chunk_id} does not say that {asked['digits']} is in {scale}s")
    stated = UNITS_NOTE.search(text)
    if stated and not scale and not says_percent and digits.as_tuple().exponent == 0:
        warnings.append(
            f"uses {asked['digits']} without a unit, but its page counts in {stated[1].lower()}s"
        )
    currency = "" if says_percent else currency_in(words)
    in_text = currencies_printed(text)
    if currency and in_text and currency not in in_text:
        raise CalculationError(f"{chunk_id} gives amounts in {', '.join(in_text)}, not {currency}")
    return Figure(
        label=label,
        value=-digits if negative else digits,
        scale="" if says_percent else scale,
        percent=says_percent,
        currency=currency,
        year=year,
        chunk=chunk,
        rows={place["row"] for place in places if place["row"]},
    ), warnings


def earlier_result(given: dict, result: Result) -> Figure:
    """An earlier result as a figure. Its exact value is used, whatever value the model wrote."""
    label = " ".join(re.sub(r"[\[\]{}<>|]", " ", str(given.get("label") or "")).split())[:120]
    years = {figure.year for figure in result.figures}
    year = years.pop() if len(years) == 1 else None
    asked = {int(found) for found in YEAR.findall(str(given.get("period") or ""))}
    if year and asked and asked != {year}:
        raise CalculationError(f"{result.id} is for {year}, not {given['period']}"[:120])
    first = result.figures[0]
    return Figure(
        label=label or "result",
        value=result.exact,
        scale=result.unit if result.unit in SCALES else "",
        percent=result.unit in ("%", "percentage points"),
        currency="" if result.unit in ("%", "times") else first.currency,
        year=year,
        chunk=first.chunk,
        rows=set(),
        result=result,
    )


# ---------- The maths ----------


def rounded(value: Decimal, places: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)


def plain(value: Decimal) -> str:
    text = f"{value:,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def written(value: Decimal, figure: Figure) -> str:
    """An amount in the same unit as `figure`."""
    if figure.result:
        value = rounded(value, 2)
    if figure.percent:
        return f"{plain(value)}%"
    sign = "-" if value < 0 else ""
    scale = f" {figure.scale}" if figure.scale else ""
    currency = f"{figure.currency} " if len(figure.currency) > 1 else figure.currency
    return f"{sign}{currency}{plain(abs(value))}{scale}"


def calculate(
    operation: str, given: list[dict], chunks: list[dict], results: dict[str, Result] | None = None
) -> Result:
    """Check every figure, then do one calculation.

    Each figure is a dict: label, value (as printed), unit, period and id (of the passage).
    `chunks` are the passages the model was given. A figure whose id is in `results` is that
    earlier result. Raises CalculationError to refuse.
    """
    if not isinstance(operation, str) or operation not in OPERATIONS:
        raise CalculationError(f"'{operation}' is not an operation the calculator has")
    fewest, most = OPERATIONS[operation]
    if not isinstance(given, list) or not fewest <= len(given) <= most:
        needed = fewest if fewest == most else f"{fewest} to {most}"
        raise CalculationError(f"{operation} needs {needed} figures")
    by_id = {chunk["id"]: chunk for chunk in chunks}
    figures, notes, warnings = [], [], []
    for item in given:
        earlier = (results or {}).get(str(item.get("id"))) if isinstance(item, dict) else None
        if earlier:
            figure, found = earlier_result(item, earlier), earlier.warnings
            notes = ["Uses unrounded earlier results."]
        else:
            figure, found = check_figure(item, by_id)
        figures.append(figure)
        warnings += [warning for warning in found if warning not in warnings]

    used = [(f.chunk["id"], f.value, f.year, f.label.lower()) for f in figures]
    if len(set(used)) < len(used):
        raise CalculationError("the same figure is used twice")
    if len({figure.percent for figure in figures}) > 1:
        raise CalculationError("a percentage cannot be combined with an amount")
    currencies = {figure.currency for figure in figures}
    if len(currencies - {""}) > 1:
        raise CalculationError(f"the figures are in different currencies: {', '.join(currencies)}")
    if len(currencies) > 1:
        warnings.append("mixes amounts of money with figures that are not")
    if any(figure.percent for figure in figures) and operation in ("growth", "annual_growth"):
        raise CalculationError("use a difference, in percentage points, to compare percentages")
    if any(figure.percent for figure in figures) and operation in ("sum", "share"):
        raise CalculationError(f"a {operation} of percentages is not meaningful")

    if operation in ("growth", "annual_growth"):
        return grow(operation, figures, warnings, notes)
    first = figures[0]
    size = SCALES.get(first.scale, 1)
    amounts = [figure.amount / size for figure in figures]  # all in the first figure's unit
    if operation in ("share", "ratio") and len({figure.value < 0 for figure in figures}) == 2:
        figures = [as_paid_out(figure, notes) for figure in figures]
        amounts = [figure.amount / size for figure in figures]
    if operation in ("sum", "average", "difference"):
        check_signs(operation, figures)
    warnings += doubts(operation, figures)
    if all(amount < 0 for amount in amounts):
        amounts = [-amount for amount in amounts]
        notes.append(SIZES)
    elif any(amount < 0 for amount in amounts):
        notes.append("A figure printed in brackets is treated as negative.")
    tidy = [
        rounded(amount, 2) if figure.result else amount
        for amount, figure in zip(amounts, figures, strict=True)
    ]
    shown = [plain(a) if a >= 0 else f"({plain(a)})" for a in tidy]
    names = [
        f"{name}, {written(figure.value, figure)}"
        for name, figure in zip(names_of(figures), figures, strict=True)
    ]
    unit = "%" if first.percent else first.scale

    if operation in ("share", "ratio"):
        if amounts[1] == 0:
            raise CalculationError("dividing by zero has no answer")
        years = {figure.year for figure in figures if figure.year}
        if operation == "share" and len(years) > 1:
            warnings.append("divides figures from different years")
        if operation == "share":
            exact = amounts[0] / amounts[1] * 100
            value, unit = rounded(exact, 1), "%"
            result = f"{value}%"
            sentence = f"{names[0]}, is {result} of {names[1]}."
        else:
            exact = amounts[0] / amounts[1]
            value, unit = rounded(exact, 2), "times"
            result = f"{value} times"
            if 0 < exact < 1:  # a part of a whole, which people usually read as a percentage
                result += f" ({rounded(exact * 100, 2)}%)"
            sentence = f"{names[0]}, is {result} {names[1]}."
        formula = f"{shown[0]} / {shown[1]} = {result}"
    elif operation == "difference":
        exact = amounts[0] - amounts[1]
        value = rounded(exact, 2)
        unit = "percentage points" if first.percent else unit
        gap = f"{plain(abs(value))} {unit}" if first.percent else written(abs(value), first)
        word = "higher" if value > 0 else "lower"
        change = f"{gap} {word} than" if value else "the same as"
        sentence = f"{names[0]}, is {change} {names[1]}."
        formula = f"{shown[0]} - {shown[1]} = {plain(value)}"
    else:
        total = sum(amounts)
        exact = total / len(amounts) if operation == "average" else total
        value = rounded(exact, 2)
        kind = "average" if operation == "average" else "total"
        sentence = f"The {kind} of {'; '.join(names)} is {written(value, first)}."
        formula = " + ".join(shown)
        if operation == "sum" and min(amounts) < 0:  # what is added comes first, then what is not
            order = sorted(range(len(amounts)), key=lambda n: amounts[n] < 0)
            words, signs = [], []
            for n, name in zip(order, names_of([figures[n] for n in order]), strict=True):
                figure, minus = figures[n], amounts[n] < 0
                words.append(
                    f"{'minus ' if minus else 'plus '}{name}, {written(abs(figure.value), figure)}"
                )
                signs.append(f"{'- ' if minus else '+ '}{plain(abs(tidy[n]))}")
            sentence = f"{', '.join(words)}, is {written(value, first)}.".removeprefix("plus ")
            formula = " ".join(signs).removeprefix("+ ")
        if operation == "average":
            formula = f"({formula}) / {len(amounts)}"
        formula += f" = {plain(value)}"
    return Result(sentence, formula, value, unit, figures, warnings, notes, exact)


def as_paid_out(figure: Figure, notes: list[str]) -> Figure:
    """The size of a payment. Its brackets mean money going out, not a negative share.

    Only for a row that rules.json lists as one of payments. Other brackets, such as a loss, stay negative.
    """
    payments = STATEMENTS.get(figure.chunk.get("statement"), {}).get("paid_out_rows")
    if figure.value >= 0 or not payments or not figure.rows:
        return figure
    if not all(re.match(payments, row, re.IGNORECASE) for row in figure.rows):
        return figure
    notes.append(f"{plain(abs(figure.value))} is money paid out, so its size is used.")
    return replace(figure, value=-figure.value)


def check_signs(operation: str, figures: list[Figure]) -> None:
    """Refuse a mix of bracketed and plain figures unless one table shows how they fit together.

    One table may print money paid out as (100) and another as 100, so adding them would subtract.
    """
    # An earlier result that is negative really is negative. Only printing is ambiguous.
    if len({not f.result and f.value < 0 for f in figures if f.value}) < 2:
        return
    if len({figure.chunk["id"] for figure in figures}) == 1 and all(f.rows for f in figures):
        if set.intersection(*(figure.rows for figure in figures)):
            return  # one row uses one convention
        if operation == "sum":
            return  # the rows of one table are printed to be added up
    if operation == "difference":
        raise CalculationError(
            "one figure is printed in brackets and the other is not, so subtracting could add it"
        )
    raise CalculationError(
        "some figures are printed in brackets and others are not, so their signs may not match"
    )


def doubts(operation: str, figures: list[Figure]) -> list[str]:
    """Warnings about figures that were read correctly but may not belong together."""
    found = []
    printed = [figure for figure in figures if not figure.result]
    signs = {figure.value < 0 for figure in printed if figure.value}
    if operation in ("share", "ratio") and len(signs) == 2:
        found.append("divides a figure in brackets by one without, so check the minus sign")
    # The size of the last digit printed: 0.1 billion for "7.5 billion".
    steps = [
        Decimal(1).scaleb(figure.value.as_tuple().exponent) * SCALES.get(figure.scale, 1)
        for figure in printed
    ]
    if steps and operation in ("difference", "sum", "average") and max(steps) >= 10 * min(steps):
        found.append("mixes an exact figure with a rounded one, so the result is approximate")
    totals = [any(row.lower().startswith("total") for row in figure.rows) for figure in figures]
    one_column = len({(figure.chunk["id"], figure.year) for figure in figures}) == 1
    if operation == "sum" and one_column and any(totals) and not all(totals):
        found.append("adds a total to other rows of its table, so something may be counted twice")
    return found


def grow(operation, figures: list[Figure], warnings: list[str], notes: list[str]) -> Result:
    """Growth from the earlier year to the later one, whatever order they were given in."""
    if None in {figure.year for figure in figures}:
        raise CalculationError("growth needs the year of both figures")
    old, new = sorted(figures, key=lambda figure: figure.year)
    years = new.year - old.year
    if years == 0:
        raise CalculationError(f"both figures are for {new.year}")
    if old.chunk["subject"] != new.chunk["subject"]:
        raise CalculationError("the two figures are about different subjects")
    if old.rows and new.rows and old.chunk is new.chunk and not old.rows & new.rows:
        warnings.append("compares two different rows of the same table")
    size = SCALES.get(new.scale, 1)
    before, after = old.amount / size, new.amount / size
    if before < 0 and after < 0:
        before, after = -before, -after
        notes.append(SIZES)
    if before <= 0 or after < 0:
        raise CalculationError("growth from a zero or negative figure has no clear meaning")
    if operation == "annual_growth":
        if years < 2:
            raise CalculationError("average annual growth needs figures at least two years apart")
        change = (after / before) ** (Decimal(1) / years) - 1
        formula = f"({plain(after)} / {plain(before)}) ^ (1 / {years}) - 1"
        pace = " a year on average"
    else:
        change = (after - before) / before
        formula = f"({plain(after)} - {plain(before)}) / {plain(before)}"
        pace = ""
    value = rounded(change * 100, 1)
    moved = "rose" if change > 0 else "fell"
    what = about(new.chunk["subject"], new.label)
    span = (
        f"from {written(old.value, old)} in {old.year} to {written(new.value, new)} in {new.year}"
    )
    sentence = (
        f"{what} {moved} {abs(value)}%{pace}, {span}."
        if change
        else f"{what} did not change, {span}."
    )
    return Result(
        sentence, f"{formula} = {value}%", value, "%", [new, old], warnings, notes, change * 100
    )
