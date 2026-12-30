"""Split parsed reports into chunks: short passages of text, or one whole table each."""

import math
import re
from itertools import groupby

from app.rules import RULES, STATEMENTS, rules_for

TEXT_LIMIT = 400  # tokens in one text chunk
MOST_AFTER_TITLE = 80  # characters
NEARBY_BLOCKS = 2  # how many blocks before a table to look at for its heading
NEARBY_CHARACTERS = 300  # how much of each to keep
INHERITED = "(Column headings inherited from the table above.)"


def count_tokens(text: str) -> int:
    """Estimate on the high side, so pieces fit the embedding model."""
    total = 0
    for part in re.findall(r"[A-Za-z]+|\d+|[^\sA-Za-z\d]", text):
        total += math.ceil(len(part) / 2) if part.isdigit() else 1 + len(part) // 8
    return total


def split_text(text: str, limit: int) -> list[str]:
    """Split between sentences, or between words when one sentence is too long."""
    parts, current = [], ""
    for sentence in re.split(r"(?<=[.!?;])\s+", text):
        units = [sentence] if count_tokens(sentence) <= limit else sentence.split()
        for unit in units:
            joined = f"{current} {unit}".strip()
            if current and count_tokens(joined) > limit:
                parts.append(current)
                current = unit
            else:
                current = joined
    return [*parts, current] if current else parts


def join_paragraphs(paragraphs: list[str]) -> list[str]:
    """Pack whole paragraphs together up to the limit."""
    parts, current = [], ""
    for paragraph in paragraphs:
        # A short one keeps its own spaces, because columns in a text file depend on them.
        is_short = count_tokens(paragraph) <= TEXT_LIMIT
        for part in [paragraph] if is_short else split_text(paragraph, TEXT_LIMIT):
            joined = f"{current}\n{part}".strip()
            if current and count_tokens(joined) > TEXT_LIMIT:
                parts.append(current)
                current = part
            else:
                current = joined
    return [*parts, current] if current else parts


def heading_row(table: str) -> str:
    return table.split("\n", 1)[0]


def has_headings(table: str) -> bool:
    return bool(heading_row(table).strip("| "))


def add_headings(tables_and_text: list[dict]) -> None:
    """Give a table without headings the headings and units of the table directly above.

    Only when both have the same number of columns. Works through the whole report in
    order, so it also covers tables that continue on the next page. Any text in between
    means it is a separate table.
    """
    previous = None
    for block in tables_and_text:
        if block["type"] == "chart":  # it stands at the end of its page, and parts no table
            continue
        is_table = block["type"] == "table"
        if is_table and not has_headings(block["text"]) and previous:
            above, own = heading_row(previous["text"]), heading_row(block["text"])
            if has_headings(previous["text"]) and above.count(" | ") == own.count(" | "):
                block["text"] = above + block["text"][len(own) :]
                block["note"] = block["note"] or previous["note"]
                block["inherited"] = True
        previous = block if is_table else None


def table_text(blocks: list[dict], position: int) -> str:
    """The table with what a reader needs beside it: nearby heading, units and headings note."""
    table = blocks[position]
    nearby = []
    for block in reversed(blocks[max(0, position - NEARBY_BLOCKS) : position]):
        if block["type"] == "table":
            break
        nearby.insert(0, block["text"][:NEARBY_CHARACTERS])
    if table["note"] and table["note"][:NEARBY_CHARACTERS] not in nearby:
        nearby.append(table["note"])
    if table.get("inherited"):
        nearby.append(INHERITED)
    return "\n".join([*nearby, table["text"]])


def name_statements(chunks: list[dict]) -> None:
    """Name each main statement that no official tag named, as in a PDF, by its title and its rows.

    Only one table for each: the longest. The parent company or a segment can have a shorter one.
    """
    tagged = {chunk["statement"] for chunk in chunks}
    for name, rule in STATEMENTS.items():
        tables = [c for c in chunks if c["kind"] == "table" and not c["statement"]]
        found = [c for c in tables if name not in tagged and is_statement(c["text"], rule)]
        if found:
            max(found, key=lambda chunk: chunk["text"].count("\n"))["statement"] = name


def is_statement(text: str, rule: dict) -> bool:
    """Whether the title stands on a line of its own above the table, and the usual rows are in it.

    An official statement with nothing but its title on that line is known by that alone.
    """
    titles = [line.strip() for line in text.split("\n|", 1)[0].splitlines()]
    if "tags" in rule and any(re.fullmatch(rule["title"], t, re.IGNORECASE) for t in titles):
        return True
    more = rf"(?:{rule['title']})(?:[\s,:(].{{0,{MOST_AFTER_TITLE}}})?"  # "for the year ended 2026"
    names = [row.split("|")[1].strip() for row in text.splitlines() if row.startswith("|")]
    return any(re.fullmatch(more, t, re.IGNORECASE) for t in titles) and all(
        any(re.search(rf"\b(?:{row})\b", name, re.IGNORECASE) for name in names)
        for row in rule["rows"]
    )


def make_chunks(report: dict) -> list[dict]:
    blocks = [dict(block) for page in report["pages"] for block in page["blocks"]]
    rules = rules_for(report["report_type"])
    sections = RULES["sections"].get(rules.get("sections"), {})
    period = report["period"]
    about = [
        f"{report['subject']} ({report['code']})",
        period and f"{rules['period_name']} {period}",
        rules.get("label"),
    ]
    # Such as 2026, 2026Q2 or 2026A for a corrected report, so that no two reports share an id.
    dated = f"{''.join(re.findall(r'\w', period)) or 0}{rules['id_mark']}"
    add_headings(blocks)
    remaining = iter(blocks)
    chunks = []
    for page in report["pages"]:
        page_blocks = [next(remaining) for _ in page["blocks"]]
        found = []  # (kind, section, text, statement) in reading order
        positions = range(len(page_blocks))
        for (kind, section), group in groupby(
            positions, key=lambda i: (page_blocks[i]["type"], page_blocks[i]["section"])
        ):
            if kind == "table":
                found += [
                    (kind, section, table_text(page_blocks, i), page_blocks[i].get("statement"))
                    for i in group
                ]
            elif kind == "chart":
                found += [(kind, section, page_blocks[i]["text"], None) for i in group]
            else:
                paragraphs = [page_blocks[i]["text"] for i in group]
                found += [(kind, section, text, None) for text in join_paragraphs(paragraphs)]
        for number, (kind, section, text, statement) in enumerate(found, start=1):
            first_line = ", ".join(filter(None, [*about, section or sections.get("before_first")]))
            chunks.append(
                {
                    "id": f"{report['code']}-{dated}-{page['index']}-{number}",
                    "kind": kind,
                    "subject": report["subject"],
                    "code": report["code"],
                    "year": report["year"],
                    "period": period,
                    "report_type": report["report_type"],
                    "section": section,
                    "statement": statement,
                    "page_index": page["index"],
                    "printed_page": page["printed_page"],
                    "place": page.get("place"),  # only in a file without pages
                    "text": f"{first_line}\n{text}",
                }
            )
    name_statements(chunks)
    return chunks


def embedding_pieces(chunk: dict, limit: int) -> list[str]:
    """Text to embed for a chunk. A table over the limit becomes groups of rows.

    Each group repeats the introduction and headings, and search points it back to the
    whole table, so no row is lost to the embedding model's length limit.
    """
    if chunk["kind"] != "table":
        return [chunk["text"]]
    intro, table = chunk["text"].split("\n| ", 1)
    headings, _, *rows = table.split("\n")
    start = split_text(f"{intro} {plain(headings)}", limit // 2)[0]
    room = limit - count_tokens(start)
    pieces, current = [], ""
    for row in rows:
        for part in split_text(plain(row), room):
            joined = f"{current}\n{part}".strip()
            if current and count_tokens(joined) > room:
                pieces.append(f"{start}\n{current}")
                current = part
            else:
                current = joined
    return [*pieces, f"{start}\n{current}"]


def plain(row: str) -> str:
    """A Markdown table row without its bars."""
    return " ".join(row.replace("|", " ").split())
