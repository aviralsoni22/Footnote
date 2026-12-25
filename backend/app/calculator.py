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
SCALES = {"thousand": 10**3, "million": 10**6, "billion": 10**9}
PRINTED = re.compile(
    r"(?P<open>\()?\$?\s?(?P<minus>(?<!\w)[-\u2212])?\$?"
    r"(?P<digits>\d[\d,]*(?:\.\d+)?)(?P<close>\))?\s?(?P<percent>%)?"
)
SIZES = "The figures are printed as negatives, so this uses their sizes."
# Rows of a cash flow statement that can only be money paid out.
PAID_OUT = re.compile(
    r"^(?!.*\b(?:proceeds|net cash|received|income|loss)\b).*"
    r"\b(?:payments?|purchases?|repurchased?|repurchases|additions to|dividends|repayments?)\b",
    re.IGNORECASE,
)
YEAR = re.compile(r"\b(?:19|20)\d\d\b")


class CalculationError(Exception):
    """The calculation was refused. The message is safe to show."""


@dataclass
class Figure:
    label: str
    value: Decimal  # as printed, negative if printed in brackets
    scale: str  # "", "thousand", "million" or "billion"
    percent: bool
    money: bool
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
            return f"{self.chunk['company']} {self.label}{when}"
        companies = {chunk["company"] for chunk in self.result.sources}
        company = f"{companies.pop()} " if len(companies) == 1 else ""
        return f"{company}{self.label}{when} [{self.result.id}]"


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


def number(digits: str) -> Decimal:
    return Decimal(digits.replace(",", ""))


def places_printed(digits: Decimal, text: str) -> list[dict]:
    """Every place a number is printed, with its sign, its row and the years it sits under."""
    found, heading, previous = [], [], ""
    for line in text.splitlines():
        table = line.startswith("|")
        if table and not previous.startswith("|"):
            heading = cells(line)
        previous = line
        parts = cells(line) if table else [line]
        for column, part in enumerate(parts):
            for match in PRINTED.finditer(part):
                if number(match["digits"]) != digits:
                    continue
                above = heading[column] if table and column < len(heading) else ""
                years = YEAR.findall(above) or (YEAR.findall(parts[0]) if table else [])
                found.append(
                    {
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
    """Return the figure as the passage prints it, and notes on anything not confirmed."""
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
    numbers = list(PRINTED.finditer(printed))
    if len(numbers) != 1:
        raise CalculationError(f"{label} needs exactly one number, not '{printed}'")
    asked = numbers[0]
    digits = number(asked["digits"])
    text = chunk["text"]
    places = places_printed(digits, text)
    if not places:
        raise CalculationError(f"{asked['digits']} is not printed in {chunk_id}")

    notes = []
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
        notes.append(f"The year of {asked['digits']} could not be checked against a heading.")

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
    scale = next((name for name in SCALES if name in words), "")
    if scale and scale not in text.lower():
        raise CalculationError(f"{chunk_id} does not say that {asked['digits']} is in {scale}s")
    stated = re.search(r"\bin (thousand|million|billion)s", text, re.IGNORECASE)
    if stated and not scale and not says_percent and "." not in asked["digits"]:
        notes.append(f"{chunk_id} gives amounts in {stated[1].lower()}s. Check the unit.")
    return Figure(
        label=label,
        value=-digits if negative else digits,
        scale="" if says_percent else scale,
        percent=says_percent,
        money=not says_percent and bool(re.search(r"\$|dollar|usd", words)),
        year=year,
        chunk=chunk,
        rows={place["row"] for place in places if place["row"]},
    ), notes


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
        money=first.money and result.unit not in ("%", "times"),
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
    return f"{sign}{'$' if figure.money else ''}{plain(abs(value))}{scale}"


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
            figure, extra = earlier_result(item, earlier), ["Uses unrounded earlier results."]
            warnings += [warning for warning in earlier.warnings if warning not in warnings]
        else:
            figure, extra = check_figure(item, by_id)
        figures.append(figure)
        notes += [note for note in extra if note not in notes]

    used = [(f.chunk["id"], f.value, f.year, f.label.lower()) for f in figures]
    if len(set(used)) < len(used):
        raise CalculationError("the same figure is used twice")
    if len({figure.percent for figure in figures}) > 1:
        raise CalculationError("a percentage cannot be combined with an amount")
    if len({figure.money for figure in figures}) > 1:
        warnings.append("mixes figures in dollars with figures that are not")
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
    names = [f"{figure.name}, {written(figure.value, figure)}" for figure in figures]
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
        if operation == "average":
            formula = f"({formula}) / {len(amounts)}"
        formula += f" = {plain(value)}"
    return Result(sentence, formula, value, unit, figures, warnings, notes, exact)


def as_paid_out(figure: Figure, notes: list[str]) -> Figure:
    """The size of a payment. Its brackets mean money going out, not a negative share.

    Only for a payment row of a cash flow statement. Other brackets, such as a loss, stay negative.
    """
    known = figure.chunk.get("statement") == "cash flow statement" and figure.rows
    if figure.value >= 0 or not known or not all(map(PAID_OUT.match, figure.rows)):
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
    if old.chunk["company"] != new.chunk["company"]:
        raise CalculationError("the two figures belong to different companies")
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
    what = f"{new.chunk['company']} {new.label}"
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
