"""Read saved 10-K filings (inline XBRL .htm/.html files) into pages of text and tables.

Usage, from the backend folder:  uv run python -m app.filings ../data/filings
Writes one JSON file per filing to data/parsed/ and prints a health line for each.
"""

import json
import re
import sys
from itertools import pairwise
from pathlib import Path

from lxml import etree

BLOCK_TAGS = {"div", "p", "li", "ul", "ol", "hr", "h1", "h2", "h3", "h4", "h5", "h6"}
FOOTNOTE_MARK = re.compile(r"\(?(\d{1,2}(\s*,\s*\d{1,2})*|[A-Za-z])\)?")
ITEM_HEADING = re.compile(r"item\s+(\d{1,2})([abc]?)\.\s*[A-Z\[]", re.IGNORECASE)
PAGE_FOOTER = re.compile(r"(?:.*\|\s*)?(\d{1,3})")
RUNNING_HEADER = re.compile(
    r"table of contents|part [iv]+|item \d+[abc]?(, \d+[abc]?)*", re.IGNORECASE
)
UNITS_NOTE = re.compile(r"\bin (thousands|millions|billions)\b", re.IGNORECASE)
OPENING_SYMBOL = re.compile(r"[$€£¥(\s]+")
CLOSING_SYMBOL = re.compile(r"[)%\s]+|\[[^\]]+\]")
YEAR_OR_DATE = re.compile(r"(\d{1,2}/\d{1,2}/)?(19|20)\d\d(\s*[–-]\s*(19|20)\d\d)?")
BULLET = re.compile(r"[•◦▪●·*–-]")


# ---------- Walking the HTML ----------


def tag_name(element) -> str:
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


def style_of(element) -> str:
    return re.sub(r"\s", "", element.get("style", "")).lower()


def clean(text: str) -> str:
    return " ".join(text.replace("\u200b", "").split())


def walk(element):
    """Yield (kind, value) in reading order. Kinds: text, break, page, table."""
    name, style = tag_name(element), style_of(element)
    if not name or name == "header" or "display:none" in style:
        return  # comments, the hidden XBRL header, hidden cells
    if name == "table":
        yield "table", element
        return
    if name == "br":
        yield "text", " "
        return
    if "page-break-before:always" in style:
        yield "page", None

    if name in BLOCK_TAGS:
        yield "break", None
    if name == "sup" or ("position:relative" in style and "top:-" in style):
        # A raised footnote mark. Bracket it so "100" with note 1 is not read as "1001".
        raised = clean("".join(element.itertext()))
        yield "text", f" [{raised.strip('()')}]" if FOOTNOTE_MARK.fullmatch(raised) else raised
    else:
        yield "text", element.text or ""
        for child in element:
            yield from walk(child)
            yield "text", child.tail or ""
    if name in BLOCK_TAGS:
        yield "break", None

    if "page-break-after:always" in style:
        yield "page", None


# ---------- Tables ----------


def cell_text(cell) -> str:
    return clean("".join(value if kind == "text" else " " for kind, value in walk(cell)))


def read_rows(table) -> list[list[tuple[int, int, str]]]:
    """Return each row as (first column, last column, text) for its non-empty cells."""
    rows = []
    rows_left = {}  # column -> how many more rows a tall (rowspan) cell from above still fills
    for tr in table.iter("{*}tr"):
        cells, column = [], 0
        tall = {}
        for cell in tr.iterchildren("{*}td", "{*}th"):
            if "display:none" in style_of(cell):
                continue
            while rows_left.get(column, 0) > 0:
                column += 1
            width, height = int(cell.get("colspan", 1)), int(cell.get("rowspan", 1))
            tall.update({c: height - 1 for c in range(column, column + width) if height > 1})
            if text := cell_text(cell):
                cells.append((column, column + width - 1, text))
            column += width
        rows_left = {c: left - 1 for c, left in rows_left.items() if left > 1} | tall
        if cells:
            rows.append(join_symbols(cells))
    return rows


def join_symbols(cells):
    """Merge "$", "(", ")" and "%" cells into the number they belong to."""
    joined = []
    for start, end, text in cells:
        if joined:
            last_start, _, last_text = joined[-1]
            opens = OPENING_SYMBOL.fullmatch(last_text)
            if opens or CLOSING_SYMBOL.fullmatch(text):
                space = " " if text.startswith("[") else ""
                joined[-1] = (last_start, end, last_text + space + text)
                continue
        joined.append((start, end, text))
    return joined


def is_value(text: str) -> bool:
    """True for table values such as "$1,234", "(5)%" and "—", but not for years, dates or words."""
    text = re.sub(r"\[[^\]]+\]", "", text).strip()
    if YEAR_OR_DATE.fullmatch(text) or re.search(r"[A-Za-z]", text):
        return False
    return bool(re.search(r"\d", text)) or bool(re.fullmatch(r"[$\s]*[—–-]\s*%?", text))


def find_columns(rows) -> list[tuple[int, int]]:
    """Work out the visible columns: cells that overlap horizontally share a column.

    Values go first and wide cells last, so a heading that spans several columns
    cannot glue them together.
    """
    cells = [cell for row in rows for cell in row]
    cells.sort(key=lambda cell: (not is_value(cell[2]), cell[1] - cell[0]))
    columns = []
    for start, end, _ in cells:
        touching = [c for c in columns if start <= c[1] and end >= c[0]]
        if len(touching) > 1:
            continue
        if touching:
            columns.remove(touching[0])
            start, end = min(start, touching[0][0]), max(end, touching[0][1])
        columns.append((start, end))
    return sorted(columns)


def count_header_rows(rows, columns) -> int:
    """Header rows are those above the first row of values, minus trailing row-group labels."""
    label_end = columns[0][1]
    has_value = [any(c[0] > label_end and is_value(c[2]) for c in row) for row in rows]
    if True not in has_value:
        return 1
    count = has_value.index(True)
    while count and all(cell[0] <= label_end for cell in rows[count - 1]):
        count -= 1
    return count


def table_to_markdown(rows) -> str:
    columns = find_columns(rows)
    header_count = count_header_rows(rows, columns)
    header = [[] for _ in columns]
    body = []
    for number, row in enumerate(rows):
        line = [""] * len(columns)
        for start, end, text in row:
            text = text.replace("|", "\\|")
            touching = [i for i, c in enumerate(columns) if start <= c[1] and end >= c[0]]
            if number >= header_count or touching[0] == 0:
                line[touching[0]] = f"{line[touching[0]]} {text}".strip()
            else:  # a heading over several columns, such as "Year Ended", applies to each
                for i in touching:
                    line[i] = f"{line[i]} {text}".strip()
        if number < header_count:
            for parts, text in zip(header, line, strict=True):
                if text and text not in parts:
                    parts.append(text)
        else:
            body.append(line)
    lines = [[" ".join(parts) for parts in header], ["---"] * len(columns), *body]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def read_table(table) -> list[dict]:
    """Return blocks for one HTML table. Tables used only for layout become text."""
    rows = read_rows(table)
    is_list = all(BULLET.fullmatch(row[0][2]) for row in rows)
    if len(rows) <= 1 or is_list:
        return [{"type": "text", "text": " ".join(c[2] for c in row)} for row in rows]
    return [{"type": "table", "text": table_to_markdown(rows)}]


# ---------- Pages ----------


def read_pages(body) -> list[dict]:
    pages, blocks, text = [], [], ""

    def end_text():
        nonlocal text
        if clean(text):
            blocks.append({"type": "text", "text": clean(text)})
        text = ""

    def end_page():
        nonlocal blocks
        end_text()
        pages.append(finish_page(len(pages) + 1, blocks))
        blocks = []

    for kind, value in walk(body):
        if kind == "text":
            text += value
        elif kind == "break":
            end_text()
        elif kind == "table":
            end_text()
            blocks.extend(read_table(value))
        elif kind == "page":
            end_page()
    end_text()
    if blocks:
        end_page()
    add_sections(pages)
    return pages


def finish_page(index: int, blocks: list[dict]) -> dict:
    """Take the printed number from the footer, drop running headers, attach units notes."""
    printed = None
    last_text = blocks[-1]["text"] if blocks and blocks[-1]["type"] == "text" else ""
    if footer := PAGE_FOOTER.fullmatch(last_text):
        printed = int(footer[1])
        blocks = blocks[:-1]
    while blocks and blocks[0]["type"] == "text" and RUNNING_HEADER.fullmatch(blocks[0]["text"]):
        blocks = blocks[1:]
    for i, block in enumerate(blocks):
        if block["type"] == "table":
            block["note"] = None
            for above in reversed(blocks[max(0, i - 3) : i]):
                if above["type"] == "table":
                    break
                if len(above["text"]) < 200 and UNITS_NOTE.search(above["text"]):
                    block["note"] = above["text"]
                    break
    return {"index": index, "printed_page": printed, "blocks": blocks}


def add_sections(pages: list[dict]) -> None:
    """Label each block with the latest "Item N." heading. Items only move forward."""
    section, position = None, (0, "")
    for page in pages:
        for block in page["blocks"]:
            heading = block["type"] == "text" and ITEM_HEADING.match(block["text"])
            if heading and len(block["text"]) < 250:
                found = (int(heading[1]), heading[2].upper())
                if found > position:
                    section, position = f"Item {found[0]}{found[1]}", found
            block["section"] = section


# ---------- Whole filing ----------


def read_facts(root) -> dict:
    """Company details from the filing's own XBRL "dei" tags."""
    tags = {}
    for element in root.iter("{*}nonNumeric"):
        name = element.get("name", "")
        if name.startswith("dei:"):
            tags.setdefault(name[4:], element)

    def value(name):
        return clean("".join(tags[name].itertext())) if name in tags else None

    period_end = None
    # The context behind DocumentType holds the reporting period as ISO dates.
    if "DocumentType" in tags:
        for context in root.iter("{*}context"):
            if context.get("id") == tags["DocumentType"].get("contextRef"):
                period_end = clean(context.findtext(".//{*}endDate") or "") or None
    year = value("DocumentFiscalYearFocus")
    return {
        "company": value("EntityRegistrantName"),
        "ticker": value("TradingSymbol"),
        "form_type": value("DocumentType"),
        "fiscal_year": int(year) if year else None,
        "period_end": period_end,
    }


def read_filing(path: Path) -> dict:
    """Read one filing. Raises lxml.etree.XMLSyntaxError if the file is cut off or malformed."""
    parser = etree.XMLParser(huge_tree=True, resolve_entities=False, no_network=True)
    root = etree.parse(str(path), parser).getroot()
    body = root.find("{*}body")
    if body is None:
        raise ValueError("no <body> found")
    return {"source": path.name, **read_facts(root), "pages": read_pages(body)}


def find_warnings(filing: dict) -> list[str]:
    warnings = [f"no {key}" for key, value in filing.items() if value is None]
    if filing["form_type"] not in (None, "10-K"):
        warnings.append(f"form type is {filing['form_type']}")
    printed = [p["printed_page"] for p in filing["pages"] if p["printed_page"] is not None]
    for before, after in pairwise(printed):
        if after != before + 1:
            warnings.append(f"printed page jumps from {before} to {after}")
    if not any(b["section"] for p in filing["pages"] for b in p["blocks"]):
        warnings.append("no Item headings found")
    return warnings


def health_line(filing: dict) -> str:
    pages = filing["pages"]
    numbered = sum(p["printed_page"] is not None for p in pages)
    tables = sum(b["type"] == "table" for p in pages for b in p["blocks"])
    unlabelled = sum(
        b["type"] == "table" and not b["text"].split("\n")[0].strip("| ")
        for p in pages
        for b in p["blocks"]
    )
    empty = sum(not p["blocks"] for p in pages)
    warnings = "; ".join(find_warnings(filing)) or "none"
    return (
        f"{filing['ticker']} {filing['period_end']}: {len(pages)} pages, {numbered} numbered, "
        f"{tables} tables ({unlabelled} without column headings), {empty} empty pages, warnings: {warnings}"
    )


def main(folder: Path) -> int:
    paths = sorted([*folder.glob("*.htm"), *folder.glob("*.html")])
    if not paths:
        print(f"No .htm or .html files in {folder}")
        return 1
    output = folder.resolve().parent / "parsed"
    output.mkdir(exist_ok=True)
    failed = 0
    for path in paths:
        try:
            filing = read_filing(path)
        except (etree.XMLSyntaxError, ValueError) as error:
            print(f"{path.name}: FAILED, {error}")
            failed = 1
            continue
        name = f"{filing['ticker'] or path.stem}-{filing['period_end'] or 'unknown'}.json".lower()
        (output / name).write_text(
            json.dumps(filing, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(health_line(filing))
    return failed


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.filings <folder of filings>")
    sys.exit(main(Path(sys.argv[1])))
