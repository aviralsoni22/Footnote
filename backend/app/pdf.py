"""Read a PDF into the same pages of text and tables that reports.py makes from a web page file.

PDFium, the library that reads the file, is not made for several threads, and a bad file can crash it.
So app/files.py runs this in a program of its own.
"""

import base64
import io
import json
import re
import sys
from collections import Counter
from itertools import pairwise

import pypdfium2 as pdfium
from PIL import Image
from pypdfium2 import raw

from app.pdf_blocks import find_tables, read_blocks
from app.pdf_charts import find_chart
from app.pdf_lines import Line, in_reading_order, read_letters
from app.reports import (
    PAGE_FOOTER,
    PART_OF_YEAR,
    Unreadable,
    add_sections,
    clean,
    finish_page,
    short_code,
)
from app.rules import DATE, NAME_ENDING, REPORT_TYPES, RULES, UNKNOWN_TYPE, rules_for

EDGE_LINES = 3  # where running headers, footers and page numbers are
PICTURE_DPI = 110  # sharp enough to read, at about 50 KB for each page
MOST_PIXELS = 2000  # along the longer side, for a page as large as a poster
NEEDS_PASSWORD = "It is locked with a password. Save a copy without one, and add that."
DAMAGED = "It is damaged or not complete, so it could not be read."
NO_TEXT = "It is a scan: it has pictures of pages, but no text that can be searched."
YEAR = re.compile(r"\b(?:19|20)\d\d\b")


# ---------- Pages ----------


def drop_running_lines(pages: list[list[Line]]) -> list[int | None]:
    """Take out headers and footers, which repeat, and return the number printed on each page.

    A page number is the one that goes up by one with every page.
    """
    # By height: with two columns, the foot of the left one is not among the last lines.
    heights = [sorted(lines, key=lambda line: -line.top) for lines in pages]
    edges = [[*lines[:EDGE_LINES], *lines[-EDGE_LINES:]] for lines in heights]
    enough = max(2, 0.3 * len(pages))
    numbers = [
        {
            int(n)
            for line in lines
            for n in re.findall(r"(?<![\d.,])\d{1,4}(?![\d.,]*\d)", line.text)
        }
        for lines in edges
    ]
    offsets = Counter(n - index for index, found in enumerate(numbers) for n in found)
    offset, times = max(offsets.items(), key=lambda pair: (pair[1], -abs(pair[0])), default=(0, 0))
    printed = [
        index + offset if times >= enough and index + offset in found else None
        for index, found in enumerate(numbers)
    ]
    if not any(printed):  # a web page saved as a PDF gives one printed page two or three sheets
        footers = [PAGE_FOOTER.fullmatch(lines[-1].text) if lines else None for lines in pages]
        alone = [int(footer[1]) for footer in footers if footer]
        if len(alone) >= enough and all(a < b for a, b in pairwise(alone)):
            printed = [int(footer[1]) if footer else None for footer in footers]
    texts = Counter(text for lines in edges for text in {alike(line) for line in lines})
    for lines, edge, number in zip(pages, edges, printed, strict=True):
        # Column headings can repeat on many pages too, and those belong to their tables.
        in_tables = {id(line) for a, b in find_tables(lines) for line in lines[a : b + 1]}
        drop = {
            id(line)
            for line in edge
            if line.text == str(number)
            or (texts[alike(line)] >= enough and id(line) not in in_tables)
        }
        lines[:] = [line for line in lines if id(line) not in drop]
    return printed


def alike(line: Line) -> str:
    return re.sub(r"\d+", "#", line.text).casefold()


# ---------- Whole report ----------


def read_facts(title: str, cover: list[Line]) -> dict:
    """What the report is about, from the title kept in the file and the first page.

    A title such as "Annual report 2026" says what kind of report it is, but not whose. Then the
    name in the largest letters on the first page is the subject.
    """
    text = "\n".join(line.text for line in cover)
    printed = [
        name for name in REPORT_TYPES if re.search(rf"\bform {name}(?!\S)", text, re.IGNORECASE)
    ]
    names = [
        line
        for line in cover
        if len(line.text) < 60
        and re.search(rf"\w.* {NAME_ENDING.pattern}$", line.text, re.IGNORECASE)
    ]
    name = largest(names)
    if " " not in title or re.search(r"\.\w{2,4}$", title):  # a file name, or nothing
        title = largest(cover)

    ended = re.search(r"\b(\w+) end(?:ed|ing):?\s+(?=(.{0,40}))", text, re.IGNORECASE)
    period_end = as_iso(ended[2]) if ended else None
    years, parts = YEAR.findall(title) or YEAR.findall(text), PART_OF_YEAR.findall(title)
    if period_end and ended[1].lower() != "year":
        period = period_end  # a quarter: its year alone would replace the other quarters
    else:
        year = period_end[:4] if period_end else years[-1] if years else ""
        period = f"{year} {parts[-1]}" if year and parts else year

    kind, subject = split_title(title)
    subject = name if printed or not subject else subject
    return {
        "subject": subject or None,
        "code": short_code(subject) or None,
        "report_type": printed[0] if printed else kind or UNKNOWN_TYPE,
        "year": int(period[:4]) if period else None,
        "period": period,
        "period_end": period_end,
    }


def largest(lines: list[Line]) -> str:
    return max(lines, key=lambda line: line.top - line.bottom).text if lines else ""


def as_iso(text: str) -> str | None:
    """A date at the start of the text as 2026-06-30, if its month is a word."""
    date = DATE.match(text)
    if not date:
        return None
    if re.fullmatch(r"\d{4}-\d\d-\d\d", date[0]):
        return date[0]
    word, year = re.search(r"[A-Za-z]{3,}", date[0]), YEAR.search(date[0])
    if not word or not year:  # 03/04/2026 is March in one country and April in another
        return None
    month = [name[:3] for name in RULES["months"][:12]].index(word[0][:3].capitalize()) + 1
    day = int(re.search(r"\d+", date[0])[0])
    return f"{year[0]}-{month:02}-{day:02}"


def split_title(title: str) -> tuple[str, str]:
    """The kind of report and its subject: "Acme annual report 2026" is an annual report on Acme."""
    words = re.sub(rf"{YEAR.pattern}|{PART_OF_YEAR.pattern}", " ", title).split()
    known = set(RULES["report_words"].split())
    is_kind = [word.strip(",.:|–—-").lower() in known for word in words]
    if True not in is_kind:
        return "", clean(" ".join(words)).strip(" ,-–—:|")
    first = is_kind.index(True)
    last = first
    while last < len(words) and is_kind[last]:
        last += 1
    kind = " ".join(words[first:last]).strip(" ,-–—:|").capitalize()
    return kind, " ".join(words[:first] + words[last:]).strip(" ,-–—:|")


def read_pdf(content: bytes, most_pages: int) -> dict:
    """Read one PDF. Raises Unreadable, with the reason in plain words."""
    try:
        document = pdfium.PdfDocument(content)
    except pdfium.PdfiumError as error:
        needs_password = error.err_code == raw.FPDF_ERR_PASSWORD
        raise Unreadable(NEEDS_PASSWORD if needs_password else DAMAGED) from None
    if len(document) > most_pages:
        raise Unreadable(
            f"It has {len(document)} pages, and the most that can be read is {most_pages}."
        )
    pages, pictures, chart_pages = [], [], []
    for page in document:
        pages.append(in_reading_order(read_letters(page)))
        pictures.append(picture_of(page))
        if chart := find_chart(page):
            # All of its words, also those printed on their side, which are not in the lines.
            words = page.get_textpage().get_text_range() if chart == "drawn" else None
            chart_pages.append((len(pages), words))
        page.close()
    if not any(pages):
        raise Unreadable(NO_TEXT)
    facts = read_facts(clean(document.get_metadata_value("Title")), pages[0])
    sections = RULES["sections"].get(rules_for(facts["report_type"]).get("sections"))

    printed = drop_running_lines(pages)
    finished = []
    for index, (lines, number) in enumerate(zip(pages, printed, strict=True), start=1):
        # The page number is out already. A number still at the end can be a label in a chart.
        page = finish_page(index, read_blocks(lines), sections, has_footer=False)
        finished.append(page | {"printed_page": number})
    add_sections(finished, sections)
    return {
        **facts,
        "untagged": True,
        "pages": finished,
        "pictures": pictures,
        "chart_pages": chart_pages,  # (page, its words if the chart is drawn, or None for a picture)
    }


def picture_of(page) -> str:
    """The page as a PNG, in base64 so that it fits in JSON. A printed page needs few colours."""
    scale = min(PICTURE_DPI / 72, MOST_PIXELS / max(page.get_size()))
    picture = page.render(scale=scale).to_pil().quantize(64, method=Image.Quantize.FASTOCTREE)
    file = io.BytesIO()
    picture.save(file, "PNG")
    return base64.b64encode(file.getvalue()).decode()


def main() -> None:
    """Read a PDF from stdin and write it as JSON to stdout. Only app/files.py starts this."""
    most_pages, memory_mb = map(int, sys.argv[1:])
    if sys.platform == "linux":  # where the app runs; Windows has no such limit
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 1_000_000,) * 2)
    try:
        report = read_pdf(sys.stdin.buffer.read(), most_pages)
    except Unreadable as error:
        report = {"problem": str(error)}
    sys.stdout.buffer.write(json.dumps(report).encode())


if __name__ == "__main__":
    main()
