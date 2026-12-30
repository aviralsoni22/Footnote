"""The marks and numbers of lists. Word prints them, but does not keep them in the text."""

import re

from app.word_tree import attribute, value

ROMAN = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l")]
ROMAN += [(40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]


class Lists:
    def __init__(self, numbering):
        self.levels, self.lists = {}, {}
        self.counts = {}  # for each list, how far each of its levels has come
        self.started = set()
        for found in numbering:
            levels = {int(attribute(x, "ilvl")): x for x in found.iterfind("{*}lvl")}
            if (number := attribute(found, "abstractNumId")) is not None:
                self.levels[number] = levels
            elif (number := attribute(found, "numId")) is not None:
                starts = {
                    int(attribute(x, "ilvl")): int(value(x, "startOverride"))
                    for x in found.iterfind("{*}lvlOverride")
                    if value(x, "startOverride")
                }
                self.lists[number] = (value(found, "abstractNumId"), starts)

    def mark(self, number: str | None, level: int) -> str:
        """What Word prints before the next item of this list, such as "3.2" or a bullet."""
        kind, starts = self.lists.get(number, (None, {}))
        levels = self.levels.get(kind, {})
        if level not in levels:
            return ""
        counts = self.counts.setdefault(kind, {})
        if number not in self.started:
            self.started.add(number)
            counts.update({at: start - 1 for at, start in starts.items()})
        counts[level] = counts.get(level, first(levels[level]) - 1) + 1
        for deeper in [at for at in counts if at > level]:
            del counts[deeper]
        if value(levels[level], "numFmt") == "bullet":
            return "•"

        def printed(match: re.Match) -> str:
            at = int(match[1]) - 1
            if at not in levels:
                return ""
            return in_letters(counts.get(at, first(levels[at])), value(levels[at], "numFmt"))

        return re.sub(r"%(\d)", printed, value(levels[level], "lvlText") or "")


def first(level) -> int:
    return int(value(level, "start") or 1)


def in_letters(count: int, kind: str | None) -> str:
    if kind == "none":
        return ""
    text = str(count)
    if count > 0 and kind in ("lowerLetter", "upperLetter"):  # after z comes aa, then bb
        text = "abcdefghijklmnopqrstuvwxyz"[(count - 1) % 26] * ((count - 1) // 26 + 1)
    elif 0 < count < 4000 and kind in ("lowerRoman", "upperRoman"):
        text = ""
        for size, letters in ROMAN:
            text += letters * (count // size)
            count %= size
    return text.upper() if kind and kind.startswith("upper") else text
