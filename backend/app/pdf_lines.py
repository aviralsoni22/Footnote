"""Join the letters of a PDF page into lines, in reading order.

A PDF only says where each letter is printed. So letters are joined into words by the gaps between
them, and a wide gap parts a line into cells.
"""

import math
import re
from collections import Counter
from itertools import pairwise
from operator import itemgetter

from pypdfium2 import raw

from app.reports import clean, is_value, join_symbols
from app.rules import CURRENCY_SIGN

# All of these are parts of the letter size.
WORD_GAP = 0.12
CELL_GAP = 0.9  # a space is about 0.3, also in lines stretched to the margin
RAISED = 0.8  # a smaller letter that stands higher is a footnote mark

RUN_GAP = 0.5  # the space between two columns of text can be narrower than between two cells

PARAGRAPH_LINES = 3  # fewer can be a long label in a table
PARAGRAPH_WIDTH = 6  # letter sizes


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
        self.in_paragraph = False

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
    def has_words(self) -> bool:
        return any(letter[4].isalpha() for letter in self.letters)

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


# ---------- Columns of text ----------


def in_reading_order(letters) -> list[Line]:
    runs = find_runs(letters)
    mark_paragraphs(runs)
    return read_columns(runs)


def mark_paragraphs(runs: list[Run]) -> None:
    """Lines close under each other are running text if most of them reach the right edge.

    Many of its lines also start in the middle of a sentence. The labels of a table do not.
    """
    stacks: list[list[Run]] = []
    for run in sorted(runs, key=lambda run: -run.middle):
        for stack in reversed(stacks):
            above = stack[-1]
            if (
                abs(run.left - above.left) < 2 * run.size
                and abs(run.size - above.size) < 0.1 * run.size
                and 0.5 * run.size < above.middle - run.middle < 1.5 * run.size
            ):
                stack.append(run)
                break
        else:
            stacks.append([run])
    for stack in stacks:
        left, right = min(run.left for run in stack), max(run.right for run in stack)
        full = [run for run in stack if run.right > right - 0.25 * (right - left)]
        goes_on = [run for run in stack if run.letters[0][4].islower()]
        if (
            len(stack) >= PARAGRAPH_LINES
            and right - left > PARAGRAPH_WIDTH * stack[0].size
            and len(full) > 0.6 * len(stack)
            and len(goes_on) > 0.3 * len(stack)
        ):
            for run in stack:
                run.in_paragraph = True


def read_columns(runs: list[Run]) -> list[Line]:
    """The left column before the right one. What stands across both starts them again below it."""
    best = max(
        find_columns_of_text(runs), key=lambda found: len(found[1]) + len(found[2]), default=None
    )
    if best is None:
        return join_runs(runs)
    return [line for part in best if part for line in read_columns(part)]


def find_columns_of_text(runs: list[Run]):
    """Every way to part these into what is above, a left side, a right side and what is below."""
    text = [run for run in runs if run.in_paragraph]
    for edge in {round(run.left) - 1 for run in text} | {round(run.right) + 1 for run in text}:
        across = [run.middle for run in runs if run.left < edge < run.right - 1]
        across += table_rows_across(runs, edge)
        for top, bottom in pairwise([math.inf, *sorted(across, reverse=True), -math.inf]):
            lines = [run for run in text if bottom < run.middle < top]
            if not lines:
                continue
            if bottom > -math.inf:  # the title of a table across the page belongs to the table
                bottom = min(run.middle for run in lines) - 0.1
            if len({run.left < edge for run in lines}) == 1:  # text beside something else
                top = max(run.middle for run in lines) + 0.1
                bottom = min(run.middle for run in lines) - 0.1
            inside = [run for run in runs if bottom < run.middle < top]
            left = [run for run in inside if run.left < edge]
            right = [run for run in inside if run.left >= edge]
            if left and right and are_columns(left, right):
                above = [run for run in runs if run.middle >= top]
                yield above, left, right, [run for run in runs if run.middle <= bottom]


def table_rows_across(runs: list[Run], edge: float) -> list[float]:
    """The height of each figure right of the edge whose label is left of it."""
    found = []
    for figure in runs:
        if figure.left < edge or not figure.is_value:
            continue
        before = [run for run in runs if run.right <= figure.left and share_a_line(run, figure)]
        label = max(before, key=lambda run: run.right, default=None)
        if label and label.left < edge and not label.in_paragraph:
            found.append(figure.middle)
    return found


def share_a_line(a: Run, b: Run) -> bool:
    return abs(a.middle - b.middle) < 0.15 * min(a.size, b.size)


def are_columns(left: list[Run], right: list[Run]) -> bool:
    """Two columns of text, or text beside something else. The parts of one table are neither."""
    text_left, text_right = (
        sum(run.in_paragraph for run in side) >= PARAGRAPH_LINES for side in (left, right)
    )
    if text_left and text_right:
        return True
    if not text_left and not text_right:
        return False
    text, other = (left, right) if text_left else (right, left)
    level = [run for run in other if any(share_a_line(run, line) for line in text)]
    if len(level) < 0.5 * len(other):
        return True
    firsts = [
        run for run in right if not any(o.left < run.left and share_a_line(o, run) for o in right)
    ]
    return text_left and sum(run.has_words for run in firsts) > 0.5 * len(firsts)
