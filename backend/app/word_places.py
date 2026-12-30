"""Turn a Word file into a report whose every part has a name that a person can find in Word.

A Word file does not say where its pages end. But Word marks where they ended when it last saved the
file, and also writes down how many there were. If both agree, a part is "page 5 in Word". If not,
no page is guessed: a part is named by its heading, or by its first words, which Word can search for.
"""

from collections import Counter

from app.reports import Unreadable, add_sections, finish_page, rules_for
from app.rules import RULES
from app.text import COVER_LINES, PART_CHARACTERS, TOO_LONG, facts_of_lines
from app.word import Word
from app.word_file import WordFile

NAME_CHARACTERS = 60
FIRST_WORDS = 6


def read_word(content: bytes, most_pages: int, name: str) -> dict:
    file = WordFile(content)
    word = Word(file)
    if not word.blocks:
        raise Unreadable("It has no text.")
    parts = by_page(word.blocks) if knows_pages(file, word) else by_heading(word.blocks)
    length = sum(len(block["text"]) for block in word.blocks)
    if len(parts) > most_pages or length > most_pages * PART_CHARACTERS:
        raise Unreadable(TOO_LONG)

    facts = read_facts(file, name, word.blocks)
    sections = RULES["sections"].get(rules_for(facts["report_type"]).get("sections"))
    name_sections(word.blocks)
    pages = []
    for index, (place, blocks) in enumerate(parts, start=1):
        kept = [{k: block[k] for k in ("type", "text", "section")} for block in blocks]
        pages.append(finish_page(index, kept, sections, has_footer=False) | {"place": place})
    if sections:  # this kind of report has official names for its sections
        add_sections(pages, sections)
    report = {**facts, "untagged": True, "pages": pages}
    if word.pictures:
        count = (
            "1 picture or chart" if word.pictures == 1 else f"{word.pictures} pictures or charts"
        )
        report["not_read"] = f"It has {count}. Only the text and tables were read."
    return report


def read_facts(file: WordFile, name: str, blocks: list[dict]) -> dict:
    text = [block for block in blocks if block["type"] == "text"]
    titles = [block["text"] for block in text if block["level"] == 0]
    about = file.part("docProps/core.xml")
    title = titles[0] if titles else (about is not None and about.findtext("{*}title")) or ""
    # A title counts as larger than a heading, and a heading as larger than ordinary text.
    sizes = {None: 1, 0: 3}
    cover = [(b["text"], sizes.get(b["level"], 2)) for b in text[:COVER_LINES]]
    return facts_of_lines(name, title, cover)


def name_sections(blocks: list[dict]) -> None:
    """Label each block with the headings above it, such as "Travel > Hotels"."""
    above = {}
    for block in blocks:
        if block["level"]:  # not the title
            above = {level: text for level, text in above.items() if level < block["level"]}
            above[block["level"]] = short(block["text"])
        block["section"] = " > ".join(above.values()) or None


def knows_pages(file: WordFile, word: Word) -> bool:
    about = file.part("docProps/app.xml")
    counted = about.findtext("{*}Pages") if about is not None else None
    return word.page > 1 and counted == str(word.page)


def by_page(blocks: list[dict]) -> list[tuple[str, list[dict]]]:
    """One part for each page. Pages that share a table are one part, because it is never cut."""
    parts = []  # (first page, last page, blocks)
    for block in blocks:
        if parts and block["first"] <= parts[-1][1]:
            parts[-1][1] = max(parts[-1][1], block["last"])
            parts[-1][2].append(block)
        else:
            parts.append([block["first"], block["last"], [block]])
    return [
        (f"page {first} in Word" if first == last else f"pages {first} to {last} in Word", found)
        for first, last, found in parts
    ]


def by_heading(blocks: list[dict]) -> list[tuple[str, list[dict]]]:
    parts, heading, size = [], None, 0
    for block in blocks:
        is_heading = block["level"] is not None
        has_text = bool(parts) and any(b["level"] is None for b in parts[-1][1])
        size += len(block["text"])
        if not parts or (is_heading and has_text):
            parts.append([None, []])
            heading, size = None, len(block["text"])
        elif has_text and size > PART_CHARACTERS:
            words = first_words(block)
            parts.append([f"“{heading}”, {words}" if heading else words, []])
            size = len(block["text"])
        if is_heading:
            heading = short(block["text"])
            parts[-1][0] = f"“{heading}”"
        parts[-1][0] = parts[-1][0] or first_words(block)
        parts[-1][1].append(block)
    seen = Counter()
    for part in parts:  # two parts can have the same heading
        seen[part[0]] += 1
        if seen[part[0]] > 1:
            part[0] += f" ({seen[part[0]]})"
    return [tuple(part) for part in parts]


def first_words(block: dict) -> str:
    words = [word for word in block["text"].replace("|", " ").split() if word.strip("-")]
    return f"from “{short(' '.join(words[:FIRST_WORDS]))}”"


def short(text: str) -> str:
    return text if len(text) <= NAME_CHARACTERS else text[:NAME_CHARACTERS].rstrip() + "…"
