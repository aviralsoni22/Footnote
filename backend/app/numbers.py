"""Read printed numbers. 1,234.56 in one report is 1.234,56 in another.

The report decides which it uses. If it does not show that clearly, a number such as 1.234 is not
read at all, because it could be one thousand or just over one.
"""

import re
from collections.abc import Iterable
from decimal import Decimal

NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# Thousands parted by a space or an apostrophe, as in 1 234 or 1'234. Not read yet.
SPACED = re.compile(r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?!\d)")
APOSTROPHE = re.compile(r"\d['’]\d{3}(?!\d)")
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
    for printed in NUMBER.findall(text):
        value = read_number(printed, mark)
        if value is not None:
            found.add(value)
        elif len(parts := re.split("[.,]", printed)) > 2:
            found |= {Decimal(part) for part in parts}
    return found


def split_numbers(text: str, mark: str) -> list[tuple[int, int]]:
    """Where numbers are parted by a space or an apostrophe. Half of one must not be used."""
    found = [*APOSTROPHE.finditer(text), *(SPACED.finditer(text) if mark != "." else ())]
    return [match.span() for match in found]
