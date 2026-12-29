"""Read printed numbers. 1,234.56 in one report is 1.234,56 in another.

The report decides which it uses. If it does not show that clearly, a number such as 1.234 is not
read at all, because it could be one thousand or just over one.
"""

import re
from collections.abc import Iterable
from decimal import Decimal

from app.rules import is_unit

NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
SPACES = " \u00a0\u2009\u202f"
# Thousands parted by a space or an apostrophe, as in 1 234 or 1'234.
SPACED = rf"(?<![\d.,])\d{{1,3}}(?P<gap>[{SPACES}'’])\d{{3}}(?:(?P=gap)\d{{3}})*(?!\d)(?:[.,]\d+)?"
WHOLE = re.compile(rf"{SPACED}|{NUMBER.pattern}")
MARKS = {".": ",", ",": "."}  # the decimal mark, and what then parts the thousands
CLEARLY = 10  # one way must be this many times as common as the other


def decimal_mark(texts: Iterable[str]) -> str:
    """The decimal mark a report uses, or "" if its numbers do not show it clearly."""
    certain, likely = dict.fromkeys(MARKS, 0), dict.fromkeys(MARKS, 0)
    for text in texts:
        for printed in NUMBER.findall(text):
            for mark, comma in MARKS.items():
                thousands = rf"[1-9]\d{{0,2}}(?:\{comma}\d{{3}})"
                if re.fullmatch(rf"{thousands}+\{mark}\d+|{thousands}{{2,}}", printed):
                    certain[mark] += 1  # 1,234.5 or 1,234,567
                elif re.fullmatch(rf"\d+\{mark}(?:\d\d?|\d{{4,}})|0\{mark}\d+", printed):
                    likely[mark] += 1  # 12.5, though it could be the number of a section
    for found in (certain, likely):
        if any(found.values()):
            mark, other = sorted(MARKS, key=lambda mark: -found[mark])
            return mark if found[mark] >= CLEARLY * found[other] else ""
    return ""


def read_number(printed: str, mark: str) -> Decimal | None:
    """What a printed number is worth, or None if that is not certain."""
    if printed.isdecimal():
        return Decimal(printed)
    if not mark:
        ways = {read_number(printed, mark) for mark in MARKS} - {None}
        return ways.pop() if len(ways) == 1 else None
    comma = MARKS[mark]
    if not re.fullmatch(rf"(?:\d+|\d{{1,3}}(?:\{comma}\d{{3}})+)(?:\{mark}\d+)?", printed):
        return None
    return Decimal(printed.replace(comma, "").replace(mark, "."))


def numbers_in(text: str, mark: str = ".") -> set[Decimal]:
    """Every number in a text. Dates such as 31.12.2026 count as three."""
    found = set()
    for match in WHOLE.finditer(text):
        printed = match[0]
        value = value_of(printed) if match["gap"] else read_number(printed, mark)
        if value is not None:
            found.add(value)
        elif len(parts := re.split("[.,]", printed)) > 2:
            found |= {Decimal(part) for part in parts}
    return found


# ---------- Thousands parted by a space ----------


def whole_numbers(text: str) -> list[str]:
    """The numbers in an answer. 8 696 is one number, so that no half of it is checked alone."""
    return [match[0] for match in WHOLE.finditer(text)]


def printed_numbers(text: str, mark: str) -> tuple[dict[str, Decimal | None], set[str]]:
    """The numbers a passage prints, with their values, and those that may be one number or two.

    "Sales 450 230" can be 450230, or 450 this year and 230 last year. Then neither is certain.
    """
    clear, unclear = {}, set()
    for line in text.splitlines():
        for match in WHOLE.finditer(line):
            if not match["gap"]:
                clear[match[0]] = read_number(match[0], mark)
            elif parts_by_mark(text, mark) and match["gap"] in SPACES:
                clear |= {half: read_number(half, mark) for half in NUMBER.findall(match[0])}
            elif is_one_number(match, line):
                clear[match[0]] = value_of(match[0])
            else:
                unclear |= {match[0], *NUMBER.findall(match[0])}
    return clear, unclear - set(clear)


def value_of(whole: str) -> Decimal | None:
    """What 8 696 or 8 696,5 is worth. After spaces, a comma or a point can only be the decimal."""
    digits = re.sub(rf"[{SPACES}'’]", "", whole)
    return read_number(digits, "," if "," in digits else ".")


def parts_by_mark(text: str, mark: str) -> bool:
    """Whether a passage writes 1,234. Then two numbers with a space between them are two."""
    marks = [MARKS[mark]] if mark else MARKS
    return any(
        re.search(rf"(?<![\d.,])[1-9]\d{{0,2}}\{comma}\d{{3}}(?!\d)", text) for comma in marks
    )


def is_one_number(match: re.Match, line: str) -> bool:
    """Whether the parts surely belong together. A cell of a table holds one figure."""
    before, after = line[: match.start()], line[match.end() :]
    if re.search(r"[\d%]\s*$", before) or re.match(r"\s*[^\w\s|]?\d", after):
        return False  # a row of figures that lost its columns
    if line.startswith("|") or match["gap"] != " ":
        return True
    word = re.match(r"\s?([^\s\d]+)", after)
    return bool(word) and (word[1][0] in ".,;:)%" or word[1][0].islower() or is_unit(word[1]))


def split_numbers(line: str, text: str, mark: str) -> list[tuple[int, int]]:
    """Where a line of a passage has thousands parted by a space. Half of one must not be used."""
    return [
        match.span()
        for match in WHOLE.finditer(line)
        if match["gap"] and not (match["gap"] in SPACES and parts_by_mark(text, mark))
    ]
