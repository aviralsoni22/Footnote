"""Split parsed filings into chunks: short passages of text, or one whole table each."""

import math
import re
from itertools import groupby

TEXT_LIMIT = 400  # tokens in one text chunk
NEARBY_BLOCKS = 2  # how many blocks before a table to look at for its heading
NEARBY_CHARACTERS = 300  # how much of each to keep
STATEMENTS = {  # the three main financial statements, by the title printed above the table
    "balance sheet": r"balance sheets?",
    "income statement": r"income statements?|statements? of (?:income|operations|earnings)",
    "cash flow statement": r"cash flows? statements?|statements? of cash flows?",
}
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
        for part in split_text(paragraph, TEXT_LIMIT):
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

    Only when both have the same number of columns. Works through the whole filing in
    order, so it also covers tables that continue on the next page. Any text in between
    means it is a separate table.
    """
    previous = None
    for block in tables_and_text:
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


def statement_name(text: str) -> str | None:
    """Which main financial statement a table is, if its title is on a line of its own above it."""
    titles = text.split("\n|", 1)[0].splitlines()
    for name, title in STATEMENTS.items():
        if any(
            re.fullmatch(f"(?:consolidated )?(?:{title})", t.strip(), re.IGNORECASE) for t in titles
        ):
            return name
    return None


def make_chunks(filing: dict) -> list[dict]:
    blocks = [dict(block) for page in filing["pages"] for block in page["blocks"]]
    add_headings(blocks)
    remaining = iter(blocks)
    chunks = []
    for page in filing["pages"]:
        page_blocks = [next(remaining) for _ in page["blocks"]]
        found = []  # (kind, section, text) in reading order
        positions = range(len(page_blocks))
        for (kind, section), group in groupby(
            positions, key=lambda i: (page_blocks[i]["type"], page_blocks[i]["section"])
        ):
            if kind == "table":
                found += [(kind, section, table_text(page_blocks, i)) for i in group]
            else:
                paragraphs = [page_blocks[i]["text"] for i in group]
                found += [(kind, section, text) for text in join_paragraphs(paragraphs)]
        for number, (kind, section, text) in enumerate(found, start=1):
            about = f"{filing['company']} ({filing['ticker']}), fiscal year {filing['fiscal_year']}"
            chunks.append(
                {
                    "id": f"{filing['ticker']}-{filing['fiscal_year']}-{page['index']}-{number}",
                    "kind": kind,
                    "company": filing["company"],
                    "ticker": filing["ticker"],
                    "fiscal_year": filing["fiscal_year"],
                    "section": section,
                    "statement": statement_name(text) if kind == "table" else None,
                    "page_index": page["index"],
                    "printed_page": page["printed_page"],
                    "text": f"{about}, {section or 'front pages'}\n{text}",
                }
            )
    return chunks


def embedding_pieces(chunk: dict, limit: int) -> list[str]:
    """Text to embed for a chunk. A table over the limit becomes groups of rows.

    Each group repeats the introduction and headings, and search points it back to the
    whole table, so no row is lost to the embedding model's length limit.
    """
    if chunk["kind"] == "text":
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
