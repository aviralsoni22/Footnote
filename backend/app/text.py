"""Read a text file into the pages that reports.py makes from a web page file.

A text file has no pages. So it is cut into parts, and each is named by its lines: "lines 61 to 118".
Nothing is made neater: columns set with spaces stay as they are, and are never turned into a table.
"""

import codecs
import re
from pathlib import Path

from app.chunks import TEXT_LIMIT, count_tokens
from app.pdf import Line, read_facts
from app.reports import Unreadable, add_sections, clean, finish_page, rules_for
from app.rules import RULES

PART_LINES = 60
PART_CHARACTERS = 4000
COVER_LINES = 60  # where to look for what the file is about
TITLE_CHARACTERS = 100  # a longer first line is a sentence, not a title

NOT_TEXT = (
    "It is not a text file, or its letters are saved in a way that is not known. Save it as UTF-8."
)
TOO_LONG = "It is too long to read. Split it into smaller files and add those."
CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f]")  # never in text, but in nearly every other file


def decode(content: bytes) -> str:
    """UTF-8, UTF-16 if it is marked as such, or the old Windows letters. Nothing else is guessed."""
    is_utf_16 = content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    for encoding in ["utf-16"] if is_utf_16 else ["utf-8-sig", "cp1252"]:
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if not CONTROL.search(text):
            return re.sub(r"\r\n?", "\n", text)
    raise Unreadable(NOT_TEXT)


def read_text(content: bytes, most_pages: int, name: str) -> dict:
    text = decode(content).strip("\f")
    if not text.strip():
        raise Unreadable("It has no text.")
    if len(text) > most_pages * PART_CHARACTERS:
        raise Unreadable(TOO_LONG)
    if "\f" in text:  # the sign for a new page, so these are real pages
        parts = [(None, page.split("\n")) for page in text.split("\f")]
    else:
        parts = parts_by_lines(text.split("\n"))
    if len(parts) > most_pages:
        raise Unreadable(TOO_LONG)

    lines = [clean(line) for line in re.split(r"[\n\f]", text) if line.strip()]
    facts = facts_of_lines(name, "", [(line, 1) for line in lines[:COVER_LINES]])
    sections = RULES["sections"].get(rules_for(facts["report_type"]).get("sections"))
    pages = [
        finish_page(index, paragraphs(lines), sections, has_footer=False) | {"place": place}
        for index, (place, lines) in enumerate(parts, start=1)
    ]
    add_sections(pages, sections)
    return {**facts, "untagged": True, "pages": pages}


def parts_by_lines(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Parts of the file with their names. A part ends at an empty line if there is one near its end."""
    parts, start = [], 0
    while start < len(lines):
        if not lines[start].strip():
            start += 1
            continue
        end, size = start, 0
        while end < len(lines) and end - start < PART_LINES:
            size += len(lines[end])
            if end > start and size > PART_CHARACTERS:
                break
            end += 1
        if end < len(lines):
            half = start + (end - start) // 2
            end = next((n for n in range(end, half, -1) if not lines[n].strip()), end)
        last = max(n for n in range(start, end) if lines[n].strip()) + 1
        name = f"lines {start + 1} to {last}" if last > start + 1 else f"line {last}"
        parts.append((name, lines[start:end]))
        start = end
    return parts


def paragraphs(lines: list[str]) -> list[dict]:
    """Each paragraph as printed. A long one goes line by line, so that no line is cut or rejoined."""
    blocks = []
    for paragraph in re.split(r"\n(?:[^\S\n]*\n)+", "\n".join(line.rstrip() for line in lines)):
        is_long = count_tokens(paragraph) > TEXT_LIMIT
        found = paragraph.split("\n") if is_long else [paragraph.strip("\n")]
        blocks += [{"type": "text", "text": text} for text in found if text.strip()]
    return blocks


def facts_of_lines(name: str, title: str, cover: list[tuple[str, float]]) -> dict:
    """What a file is about, from its title and its first lines, each with how large it is.

    The first line stands for a missing title. The name of the file helps where they say nothing.
    """
    file_name = clean(re.sub(r"[_-]+", " ", Path(name).stem))
    first = cover[0][0] if cover else ""
    title = title or (first if len(first) <= TITLE_CHARACTERS else file_name)
    # Its name comes last, so a year in it counts for more than one somewhere in the text.
    lines = [*cover, (file_name, 0)]
    return read_facts(title, [Line([(0, 0, text)], 0, size) for text, size in lines if text])
