"""Join the letters of a PDF page into lines, in reading order.

A PDF only says where each letter is printed. So letters are joined into words by the gaps between
them, and a wide gap parts a line into cells.
"""

import math
import re
from collections import Counter
from operator import itemgetter

from pypdfium2 import raw

from app.reports import clean, is_value, join_symbols
from app.rules import CURRENCY_SIGN

# All of these are parts of the letter size.
WORD_GAP = 0.12
CELL_GAP = 0.9  # a space is about 0.3, also in lines stretched to the margin
RAISED = 0.8  # a smaller letter that stands higher is a footnote mark

RUN_GAP = 0.5  # the space between two columns of text can be narrower than between two cells


class Line:
    def __init__(self, cells: list[tuple[float, float, str]], bottom: float, top: float):
        self.cells, self.bottom, self.top = cells, bottom, top
        self.left, self.right = cells[0][0], cells[-1][1]
        self.text = clean(" ".join(text for *_, text in cells))
        self.values = [cell for cell in cells[1:] if is_value(cell[2])]


# ---------- Letters to lines ----------


def read_letters(page) -> list[tuple[float, float, float, float, str]]:
    """Each letter as (left, right, bottom, top, letter), turned so that most of the text is upright.

    What is printed in another direction, such as a watermark, is left out.
    """
    text = page.get_textpage()
    box = raw.FS_RECTF()  # the room a letter takes up, with the space around it
    found = {}  # quarter turns -> letters
    for number in range(text.count_chars()):
        letter = chr(raw.FPDFText_GetUnicode(text, number))
        if letter.isspace() or not letter.isprintable():
            continue
        turns = raw.FPDFText_GetCharAngle(text, number) / (math.pi / 2)
        if abs(turns - round(turns)) > 0.05 or not raw.FPDFText_GetLooseCharBox(text, number, box):
            continue
        sides = {
            0: (box.left, box.right, box.bottom, box.top),
            1: (-box.top, -box.bottom, box.left, box.right),
            2: (-box.right, -box.left, -box.top, -box.bottom),
            3: (box.bottom, box.top, -box.right, -box.left),
        }[round(turns) % 4]
        if sides[1] > sides[0] and sides[3] > sides[2]:
            found.setdefault(round(turns) % 4, []).append((*sides, letter))
    return max(found.values(), key=len, default=[])


class Run:
    """Letters that follow each other closely on one height: a cell, or one line of one column."""

    def __init__(self, letter):
        self.letters = [letter]
        self.left, self.right, self.bottom, self.top, _ = letter

    def add(self, letter) -> None:
        self.letters.append(letter)
        self.right = max(self.right, letter[1])
        # A raised footnote mark must not make the line look higher.
        if letter[3] - letter[2] > self.size:
            self.bottom, self.top = letter[2], letter[3]

    @property
    def size(self) -> float:
        return self.top - self.bottom

    @property
    def reach(self) -> float:
        """How far the next letter can be. The mark before a list item stands apart from its text."""
        is_mark = len(self.letters) == 1 and not self.letters[0][4].isalnum()
        return (2 if is_mark else RUN_GAP) * self.size

    @property
    def middle(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def is_value(self) -> bool:
        return is_value(clean("".join(letter[4] for letter in self.letters)))


def find_runs(letters) -> list[Run]:
    runs, near = [], []
    for letter in sorted(letters, key=itemgetter(0)):
        left, _, bottom, top, _ = letter
        near = [run for run in near if left - run.right < run.reach]
        fits = [
            run
            for run in near
            if left > run.right - run.size  # the letters of "ffi" can be one sign, in one place
            and (run.bottom < (bottom + top) / 2 < run.top or bottom < run.middle < top)
        ]
        if fits:
            min(fits, key=lambda run: abs(run.middle - (bottom + top) / 2)).add(letter)
        else:
            near.append(Run(letter))
            runs.append(near[-1])
    return runs


def join_runs(runs: list[Run]) -> list[Line]:
    """Runs at the same height share a line, if none of them stand in each other's way."""
    rows: list[list[Run]] = []
    for run in sorted(runs, key=lambda run: -run.middle):
        row = next(
            (
                row
                for row in rows[-3:]
                if any(
                    o.bottom < run.middle < o.top or run.bottom < o.middle < run.top for o in row
                )
                and not any(o.left < run.right and run.left < o.right for o in row)
            ),
            None,
        )
        if row:
            row.append(run)
        else:
            rows.append([run])
    return [make_line([letter for run in row for letter in run.letters]) for row in rows]


def make_line(letters) -> Line:
    sizes = Counter(round(top - bottom, 1) for _, _, bottom, top, _ in letters)
    size = sizes.most_common(1)[0][0]
    middle = next((b + t) / 2 for _, _, b, t, _ in letters if round(t - b, 1) == size)
    cells, was_raised = [], False
    for left, right, bottom, top, letter in sorted(letters, key=itemgetter(0)):
        # "100" with note 1 must not become "1001".
        is_raised = top - bottom < RAISED * size and (bottom + top) / 2 > middle + 0.1 * size
        gap = left - cells[-1][1] if cells else math.inf
        if was_raised and not is_raised:
            cells[-1][2] += "]"
        # A new amount can stand close to the one before it: "7% $178" or "$31 (3)".
        is_next = (
            cells
            and gap > WORD_GAP * size
            and re.match(rf"{CURRENCY_SIGN}|\(", letter)
            and is_value(cells[-1][2])
        )
        if gap > CELL_GAP * size or is_next:
            cells.append([left, right, "[" if is_raised else ""])
        elif is_raised and not was_raised:
            cells[-1][2] += " ["
        elif gap > WORD_GAP * size:
            cells[-1][2] += " "
        cells[-1][1] = max(cells[-1][1], right)
        cells[-1][2] += letter
        was_raised = is_raised
    if was_raised:
        cells[-1][2] += "]"
    tidy = [
        (left, right, re.sub(rf"({CURRENCY_SIGN}) (?=[\d(])", r"\1", clean(text)))
        for left, right, text in cells
    ]
    return Line(
        join_symbols(tidy), min(found[2] for found in letters), max(found[3] for found in letters)
    )


def in_reading_order(letters) -> list[Line]:
    return join_runs(find_runs(letters))
