"""Read report files (.htm/.html, with official data tags or without) into pages of text and tables.

Usage, from the backend folder:  uv run python -m app.reports ../data/reports
Writes one JSON file per report to data/parsed/ and prints a health line for each.
"""

import hashlib
import json
import re
import sys
import unicodedata
from itertools import pairwise
from pathlib import Path

from lxml import etree

from app.rules import (
    CURRENCY_SIGN,
    RULES,
    STATEMENTS,
    UNITS_NOTE,
    UNKNOWN_TYPE,
    rules_for,
)

BLOCK_TAGS = {"div", "p", "li", "ul", "ol", "hr", "h1", "h2", "h3", "h4", "h5", "h6"}
FOOTNOTE_MARK = re.compile(r"\(?(\d{1,2}(\s*,\s*\d{1,2})*|[A-Za-z])\)?")
PAGE_FOOTER = re.compile(r"(?:.*\|\s*)?(\d{1,3})")
PART_OF_YEAR = re.compile(r"\b(?:Q[1-4]|H[12])\b")
OPENING_SYMBOL = re.compile(rf"(?:{CURRENCY_SIGN}|[(\s])+")
CLOSING_SYMBOL = re.compile(r"[)%\s]+|\[[^\]]+\]")
YEAR_OR_DATE = re.compile(r"(\d{1,2}/\d{1,2}/)?(19|20)\d\d(\s*[–-]\s*(19|20)\d\d)?")
BULLET = re.compile(r"[•◦▪●·*–-]")


class Unreadable(ValueError):
    """Why a file cannot be used, in words for the person who added it."""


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
    return bool(re.search(r"\d", text)) or bool(
        re.fullmatch(rf"(?:{CURRENCY_SIGN}|\s)*[—–-]\s*%?", text)
    )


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
    blocks = table_blocks(read_rows(table))
    if blocks and blocks[0]["type"] == "table":
        # The official (XBRL) name of every figure. mark_statements uses them, then drops them.
        names = {tag.get("name", "").split(":")[-1] for tag in table.iter("{*}nonFraction")}
        blocks[0]["tags"] = names
    return blocks


def table_blocks(rows) -> list[dict]:
    is_list = all(BULLET.fullmatch(row[0][2]) for row in rows)
    if len(rows) <= 1 or is_list:
        return [{"type": "text", "text": " ".join(c[2] for c in row)} for row in rows]
    return [{"type": "table", "text": table_to_markdown(rows)}]


# ---------- Pages ----------


def read_pages(body, sections: dict | None = None) -> list[dict]:
    """`sections` says how this kind of report marks its sections, if we know."""
    pages, blocks, text = [], [], ""

    def end_text():
        nonlocal text
        if clean(text):
            blocks.append({"type": "text", "text": clean(text)})
        text = ""

    def end_page():
        nonlocal blocks
        end_text()
        pages.append(finish_page(len(pages) + 1, blocks, sections))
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
    add_sections(pages, sections)
    mark_statements(pages)
    return pages


def finish_page(
    index: int, blocks: list[dict], sections: dict | None, has_footer: bool = True
) -> dict:
    """Take the printed number from the footer, drop running headers, attach units notes."""
    printed = None
    last_text = blocks[-1]["text"] if blocks and blocks[-1]["type"] == "text" else ""
    footer = PAGE_FOOTER.fullmatch(last_text) if has_footer else None
    if footer:
        printed = int(footer[1])
        blocks = blocks[:-1]
    header = sections and re.compile(sections["running_header"], re.IGNORECASE)
    while header and blocks and blocks[0]["type"] == "text" and header.fullmatch(blocks[0]["text"]):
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


def add_sections(pages: list[dict], sections: dict | None) -> None:
    """Label each block with the latest numbered heading. Sections only move forward."""
    section, position = None, (0, "")
    numbered = sections and re.compile(sections["heading"], re.IGNORECASE)
    for page in pages:
        for block in page["blocks"]:
            heading = numbered and block["type"] == "text" and numbered.match(block["text"])
            if heading and len(block["text"]) < 250:
                found = (int(heading[1]), heading[2].upper())
                if found > position:
                    section, position = f"{sections['name']} {found[0]}{found[1]}", found
            block["section"] = section


def mark_statements(pages: list[dict]) -> None:
    """Name the main statements by the official tags on their figures, not by their titles.

    Notes repeat some of the same figures, so the matching table with the most tags is the one.
    """
    tables = [(b, b.pop("tags")) for page in pages for b in page["blocks"] if "tags" in b]
    for statement, rule in STATEMENTS.items():
        found = [(len(tags), block) for block, tags in tables if has_tags(tags, rule.get("tags"))]
        if found:
            max(found, key=lambda pair: pair[0])[1]["statement"] = statement


def has_tags(tags: set[str], needed: list[list[str]] | None) -> bool:
    """Every group needs one of its tags. A star at the end of a tag stands for any ending."""
    if not needed:  # such as the key figures, which have no official tag
        return False

    def has(wanted: str) -> bool:
        if wanted.endswith("*"):
            return any(tag.startswith(wanted[:-1]) for tag in tags)
        return wanted in tags

    return all(any(map(has, group)) for group in needed)


# ---------- Whole report ----------


def read_facts(root) -> dict:
    """What the report is about, from its own data tags where it has them, or else its title.

    The subject is a company, a department or a topic: whatever the report names.
    """
    tags = {}
    for element in root.iter("{*}nonNumeric"):
        tags.setdefault(element.get("name", ""), element)

    def tagged(fact):
        return next((tags[name] for name in RULES["facts"][fact] if name in tags), None)

    def value(fact):
        return clean("".join(tagged(fact).itertext())) if tagged(fact) is not None else ""

    period_end = None
    # The context behind the report type holds the reporting period as ISO dates.
    if tagged("report_type") is not None:
        for context in root.iter("{*}context"):
            if context.get("id") == tagged("report_type").get("contextRef"):
                period_end = clean(context.findtext(".//{*}endDate") or "") or None
    subject, report_type, year, part = map(value, ("subject", "report_type", "year", "part"))
    if not report_type:  # no data tags, so the title has to say what it is
        report_type = UNKNOWN_TYPE
        title = clean(root.findtext("{*}head/{*}title") or "")
        years, parts = re.findall(r"\b(?:19|20)\d\d\b", title), PART_OF_YEAR.findall(title)
        year, part = years[-1] if years else "", parts[-1] if parts else ""
        for found in filter(None, (year, part)):
            title = re.sub(rf"\b{found}\b", "", title)
        subject = subject or clean(title).strip(" ,-–—:")
    if year:
        period = f"{year} {part}" if part and part != RULES["whole_year"] else year
    else:
        period = period_end or ""
    return {
        "subject": subject or None,
        "code": short_code(value("code") or subject) or None,
        "report_type": report_type,
        "year": int(period[:4]) if period else None,
        "period": period,  # such as 2026, 2026 Q2 or 2026-05-14, or "" if it gives none
        "period_end": period_end,
    }


def short_code(name: str) -> str:
    """The official short code, or one made from the name: "Travel policy" becomes TRAVEL.POLICY.

    Letters, digits and dots only, because it becomes part of every citation.
    """
    code = ".".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFC", name).upper()))
    if len(code) <= 20:
        return code
    # Two long names can start alike, and one report must not replace the other.
    return f"{code[:15].strip('.')}.{hashlib.sha256(code.encode()).hexdigest()[:4].upper()}"


def read_report(name: str, content: bytes) -> dict:
    """Read one report. Raises lxml.etree.XMLSyntaxError if the file is cut off or malformed."""
    parser = etree.XMLParser(huge_tree=True, resolve_entities=False, no_network=True)
    root = etree.fromstring(content, parser)
    body = root.find("{*}body")
    if body is None:
        raise ValueError("no <body> found")
    facts = read_facts(root)
    sections = RULES["sections"].get(rules_for(facts["report_type"]).get("sections"))
    return {"source": name, **facts, "pages": read_pages(body, sections)}


def missing_statements(report: dict) -> list[str]:
    """The statements this kind of report must have, but in which no table has their tags."""
    if report.get("untagged"):  # a PDF has no tags to go by
        return []
    marked = {block.get("statement") for page in report["pages"] for block in page["blocks"]}
    needed = rules_for(report["report_type"]).get("needs", [])
    return [name for name in needed if name not in marked]


def find_problems(report: dict) -> list[str]:
    """Reasons not to use a report for answers. Unlike a warning, one is enough to hold it back."""
    problems = [] if report["subject"] else ["it does not say a company or title"]
    if not any(page["blocks"] for page in report["pages"]):
        problems.append("it has no text")
    has_numbers = any(page["printed_page"] for page in report["pages"])
    if rules_for(report["report_type"]).get("needs_page_numbers") and not (
        has_numbers or report.get("untagged")
    ):
        problems.append("no page numbers were found")
    if missing := missing_statements(report):
        problems.append(f"no {' or '.join(missing)} was found")
    return problems


def find_warnings(report: dict) -> list[str]:
    warnings = [f"no {key.replace('_', ' ')}" for key, value in report.items() if not value]
    printed = [p["printed_page"] for p in report["pages"] if p["printed_page"] is not None]
    for before, after in pairwise(printed):
        if after != before + 1:
            warnings.append(f"printed page jumps from {before} to {after}")
    warnings += [f"no {name} found by its tags" for name in missing_statements(report)]
    has_sections = any(b["section"] for p in report["pages"] for b in p["blocks"])
    if rules_for(report["report_type"]).get("sections") and not has_sections:
        warnings.append("no section headings found")
    return warnings


def health_line(report: dict) -> str:
    pages = report["pages"]
    numbered = sum(p["printed_page"] is not None for p in pages)
    tables = sum(b["type"] == "table" for p in pages for b in p["blocks"])
    unlabelled = sum(
        b["type"] == "table" and not b["text"].split("\n")[0].strip("| ")
        for p in pages
        for b in p["blocks"]
    )
    empty = sum(not p["blocks"] for p in pages)
    warnings = "; ".join(find_warnings(report)) or "none"
    return (
        f"{report['code']} {report['period_end'] or report['period']}: {len(pages)} pages, {numbered} numbered, "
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
            report = read_report(path.name, path.read_bytes())
        except (etree.XMLSyntaxError, ValueError) as error:
            print(f"{path.name}: FAILED, {error}")
            failed = 1
            continue
        parts = [report["code"] or path.stem, report["period_end"] or report["period"]]
        parts.append(
            rules_for(report["report_type"])["id_mark"]
        )  # a corrected one is kept beside it
        name = "-".join(filter(None, parts)).lower()
        (output / f"{name}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(health_line(report))
    return failed


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.reports <folder of files>")
    sys.exit(main(Path(sys.argv[1])))
