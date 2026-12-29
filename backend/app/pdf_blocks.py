"""Turn the lines of a PDF page into tables and paragraphs.

Lines whose figures stand under each other become a table. A table that cannot be read with
certainty stays text: a figure in the wrong column is worse than no column.
"""

from itertools import pairwise

from app.pdf_lines import Line
from app.reports import count_header_rows, find_columns, is_value, table_to_markdown

PARAGRAPH_GAP = 0.5  # part of the letter size
COLUMN_STEP = 5  # letter sizes: a line that starts further away is in another column
MOST_LABEL_LINES = 4  # between two lines of figures in one table
MOST_HEADING_LINES = 6
FAR_ABOVE = 4  # letter sizes


# ---------- Tables ----------


def join_labels(lines: list[Line]) -> list[Line]:
    """A label can be printed a little higher than its figures, and is then a line of its own."""
    joined = []
    for line in lines:
        above = joined[-1] if joined else None
        if (
            above
            and all(is_value(cell[2]) for cell in line.cells)
            and not is_value(above.cells[-1][2])
            and above.right < line.left
            and line.top - above.bottom > 0.3 * (line.top - line.bottom)
        ):
            cells = [*above.cells, *line.cells]
            joined[-1] = Line(cells, line.bottom, above.top)
        else:
            joined.append(line)
    return joined


def find_tables(lines: list[Line]) -> list[tuple[int, int]]:
    """The first and last line of each table."""
    tables = []
    rows = [number for number, line in enumerate(lines) if line.values]
    for number in rows:
        if tables and belong_together(lines, tables[-1][-1], number):
            tables[-1].append(number)
        else:
            tables.append([number])
    found = []
    for rows in tables:
        top = find_top(lines, rows, found[-1][1] + 1 if found else 0)
        # One line of figures is a table only under headings of its own, such as two years.
        if len(rows) > 1 or any(len(line.cells) > 1 for line in lines[top : rows[0]]):
            found.append((top, rows[-1]))
    return found


def belong_together(lines: list[Line], above: int, below: int) -> bool:
    """Whether two lines of figures are in one table: a figure of one stands under one of the other,
    and only labels are in between."""
    between = lines[above + 1 : below]
    first_value = min(cell[0] for number in (above, below) for cell in lines[number].values)
    return (
        len(between) <= MOST_LABEL_LINES
        and any(
            a[0] < b[1] and b[0] < a[1] for a in lines[above].values for b in lines[below].values
        )
        and all(len(line.cells) == 1 and line.left < first_value for line in between)
        and all(line.right <= lines[below].right for line in between)
    )


def find_top(lines: list[Line], rows: list[int], start: int) -> int:
    """Column headings stand above the figures. Take them, and labels under them, but no title."""
    first_value = min(cell[0] for number in rows for cell in lines[number].values)
    top = rows[0]
    for number in range(rows[0] - 1, max(start, rows[0] - MOST_HEADING_LINES) - 1, -1):
        line, below = lines[number], lines[number + 1]
        # The end of another column can come right before the table, but stands far above it.
        if not 0 <= line.top - below.top < FAR_ABOVE * (line.top - line.bottom):
            break
        if any(cell[0] > first_value - (cell[1] - cell[0]) / 2 for cell in line.cells):
            top = number
        elif line.right > first_value:
            break
    return top


def read_table(lines: list[Line]) -> str | None:
    """As Markdown, or None if a figure cannot be given to one column with certainty."""
    # Two halves of a wide table can be a little out of line, so cells are made a little narrower.
    rows = [[trimmed(cell) for cell in line.cells] for line in lines]
    left = min(line.left for line in lines)
    first_value = min(cell[0] for line in lines for cell in line.values)
    for number, ((start, end, text), *rest) in enumerate(rows):
        if end < first_value:  # a label set in a little is still in the first column
            rows[number] = [(left, end, text), *rest]
    columns = find_columns(rows)
    for row in rows[count_header_rows(rows, columns) :]:
        used = [
            [i for i, (start, end) in enumerate(columns) if cell[0] <= end and cell[1] >= start]
            for cell in row
        ]
        if any(len(found) != 1 for found, cell in zip(used, row, strict=True) if is_value(cell[2])):
            return None
        firsts = [found[0] for found in used]
        if len(set(firsts)) != len(firsts):
            return None
    return table_to_markdown(rows)


def trimmed(cell: tuple[float, float, str]) -> tuple[float, float, str]:
    left, right, text = cell
    edge = 0.05 * (right - left) if is_value(text) else 0
    return left + edge, right - edge, text


# ---------- Tables and paragraphs ----------


def read_blocks(lines: list[Line]) -> list[dict]:
    lines = join_labels(lines)
    margin = max((line.right for line in lines), default=0)
    blocks, start = [], 0
    for first, last in find_tables(lines):
        blocks += read_paragraphs(lines[start:first], margin)
        if table := read_table(lines[first : last + 1]):
            blocks.append({"type": "table", "text": table})
        else:
            blocks += [{"type": "text", "text": line.text} for line in lines[first : last + 1]]
        start = last + 1
    return blocks + read_paragraphs(lines[start:], margin)


def read_paragraphs(lines: list[Line], page_margin: float) -> list[dict]:
    """Lines close together are one paragraph, until one ends before the right margin."""
    columns: list[list[Line]] = []
    for line in lines:
        above = columns[-1][-1] if columns else None
        if (
            above
            and line.top < above.top
            and abs(line.left - above.left) < COLUMN_STEP * (line.top - line.bottom)
        ):
            columns[-1].append(line)
        else:
            columns.append([line])
    return [
        block
        for column in columns
        for block in join_lines(
            column, max(line.right for line in column) if is_text(column) else page_margin
        )
    ]


def is_text(lines: list[Line]) -> bool:
    """Not titles in the middle of the page, which stay apart: they do not start in small letters."""
    return sum(line.text[:1].islower() for line in lines) > 0.3 * len(lines)


def join_lines(lines: list[Line], margin: float) -> list[dict]:
    paragraphs = []
    for above, line in pairwise([None, *lines]):
        size = line.top - line.bottom
        goes_on = (
            above is not None
            and len(above.cells) == len(line.cells) == 1
            and -size < above.bottom - line.top < PARAGRAPH_GAP * size
            and abs((above.top - above.bottom) - size) < 0.1 * size
            and abs(line.left - above.left) < 2 * size  # a centred title starts anywhere
            and above.right > margin - 0.25 * (margin - above.left)
        )
        if goes_on:
            space = "" if paragraphs[-1].endswith("-") else " "
            paragraphs[-1] += space + line.text
        else:
            paragraphs.append(line.text)
    return [{"type": "text", "text": text} for text in paragraphs]
