"""Read the text of a Word file into the same blocks that reports.py makes from a web page file.

Changes that are being tracked are read as if all were accepted. Hidden text, comments, the table of
contents, and what repeats at the top and bottom of each page are left out. Notes at the foot of a
page follow the paragraph or table that refers to them. Pictures and charts are only counted.
"""

import re

from app.reports import FOOTNOTE_MARK, clean, join_symbols, table_blocks, tag_name
from app.word_file import WordFile
from app.word_lists import Lists
from app.word_tree import WRAPPERS, attribute, inside, is_on, value

# Taken out by a tracked change, not part of the text, or a second copy for an older Word.
LEFT_OUT = {"del", "moveFrom", "pPr", "rPr", "instrText", "Fallback"}
PICTURES = {"blip", "imagedata", "chart"}


class Word:
    """Reads a file from start to end. `blocks` holds the result.

    Each block has the page it starts and ends on, counted by the marks Word leaves where a page
    began when it last saved the file, and its level if it is a heading.
    """

    def __init__(self, file: WordFile):
        styles = file.beside("styles.xml")
        self.levels = heading_levels(styles)
        self.style_lists = {
            attribute(style, "styleId"): style.find("{*}pPr/{*}numPr")
            for style in styles.iter("{*}style")
        }
        self.lists = Lists(file.beside("numbering.xml"))
        self.notes = {
            (kind, attribute(note, "id")): note
            for kind in ("footnote", "endnote")
            for note in file.beside(f"{kind}s.xml")
        }
        self.blocks, self.page, self.pictures = [], 1, 0
        self.joined = ""  # the start of a paragraph whose end was deleted
        self.noted, self.waiting = 0, []  # how many notes so far, and those to print next
        self.began = None  # the page of the first word since this was last cleared
        self.read(file.body)

    def read(self, container) -> None:
        for child in container:
            name = tag_name(child)
            if name == "p":
                self.paragraph(child)
            elif name == "tbl":
                self.end_joined()
                self.table(child)
            elif name in WRAPPERS:
                self.read(child)
        self.end_joined()

    def end_joined(self) -> None:
        self.add(self.joined, None, self.page)
        self.joined = ""

    def list_mark(self, about) -> str:
        style = value(about, "pStyle")
        found = None if about is None else about.find("{*}numPr")
        found = self.style_lists.get(style) if found is None else found
        if found is None:
            return ""
        return self.lists.mark(value(found, "numId"), int(value(found, "ilvl") or 0))

    def paragraph(self, element) -> None:
        about = element.find("{*}pPr")
        style = self.levels.get(value(about, "pStyle"))
        if style == "contents":
            return
        level = heading_level(value(about, "outlineLvl"), style)
        text, self.joined, boxes = self.joined, "", []
        mark = "" if text else self.list_mark(about)
        for kind, found in self.walk(element):
            if kind == "text":
                if mark and found.strip():  # an empty item prints its number, but says nothing
                    text, mark = f"{mark} ", ""
                text += found
            elif kind == "box":
                boxes.append(found)
            elif kind == "page":
                self.add(text, level, self.page - 1)
                text = ""
        if about is not None and about.find("{*}rPr/{*}del") is not None:
            self.joined = text
        else:
            self.add(text, level, self.page)
        self.print_notes()
        for box in boxes:
            self.read(box)

    def add(self, text: str, level: int | None, page: int) -> None:
        if text := clean(text):
            block = {"type": "text", "text": text, "level": level, "first": page, "last": page}
            self.blocks.append(block)

    def table(self, element) -> None:
        rows, self.began = [], None
        for row in inside(element, "tr"):
            if row.find("{*}trPr/{*}del") is not None:
                continue
            cells, column = [], int(value(row, "trPr/gridBefore") or 0)
            for cell in inside(row, "tc"):
                about = cell.find("{*}tcPr")
                width = int(value(about, "gridSpan") or 1)
                goes_on = value(about, "vMerge", "restart") != "restart"  # from the cell above it
                if not goes_on and (text := self.cell_text(cell)):
                    cells.append((column, column + width - 1, text))
                column += width
            if cells:
                rows.append(join_symbols(cells))
        for block in table_blocks(rows):
            self.blocks.append(block | {"level": None, "first": self.began, "last": self.page})
        self.print_notes()

    def cell_text(self, element) -> str:
        """All words in it, also those of a table or a box inside it."""
        words = []
        for paragraph in element.iter("{*}p"):
            if any(tag_name(above) in LEFT_OUT for above in paragraph.iterancestors()):
                continue
            words.append("".join(found for kind, found in self.walk(paragraph) if kind == "text"))
        return clean(" ".join(words))

    def walk(self, element):
        """Yield (kind, value) in reading order. Kinds: text, page (a new one begins), box."""
        name = tag_name(element)
        about = element.find("{*}rPr") if name == "r" else None
        if name in LEFT_OUT or is_on(about, "vanish"):
            return
        if name == "t":
            if self.began is None and element.text and element.text.strip():
                self.began = self.page
            yield "text", element.text or ""
        elif name in ("tab", "br", "cr"):
            yield "text", " "
        elif name == "noBreakHyphen":
            yield "text", "-"
        elif name == "lastRenderedPageBreak":
            self.page += 1
            yield "page", None
        elif name in ("footnoteReference", "endnoteReference"):
            self.noted += 1
            note = self.notes.get((name.removesuffix("Reference"), attribute(element, "id")))
            if note is not None:
                self.waiting.append((self.noted, note))
            yield "text", f" [{self.noted}]"
        elif name == "txbxContent":
            yield "box", element
        elif value(about, "vertAlign") == "superscript":
            # A raised footnote mark. Bracket it so "100" with note 1 is not read as "1001".
            if any(tag_name(child).endswith("Reference") for child in element):
                for child in element:
                    yield from self.walk(child)
                return
            raised = clean(
                "".join(
                    found for child in element for kind, found in self.walk(child) if kind == "text"
                )
            )
            yield "text", f" [{raised.strip('()')}]" if FOOTNOTE_MARK.fullmatch(raised) else raised
        else:
            self.pictures += name in PICTURES
            for child in element:
                yield from self.walk(child)

    def print_notes(self) -> None:
        waiting, self.waiting = self.waiting, []
        for number, note in waiting:
            self.add(f"[{number}] {self.cell_text(note)}", None, self.page)


def heading_levels(styles) -> dict:
    """The level of each style: 0 for the title, 1 and up for headings, "contents", or None."""
    found = {attribute(style, "styleId"): style for style in styles.iter("{*}style")}

    def level(style, depth=0):
        name = (value(style, "name") or "").lower()
        if re.fullmatch(r"toc \d", name):
            return "contents"
        if name == "title":
            return 0
        above = found.get(value(style, "basedOn"))
        inherited = level(above, depth + 1) if above is not None and depth < 20 else None
        return heading_level(value(style, "pPr/outlineLvl"), inherited)

    return {style_id: level(style) for style_id, style in found.items()}


def heading_level(outline: str | None, otherwise):
    """Word counts from 0, and 9 stands for ordinary text."""
    if not outline:
        return otherwise
    return int(outline) + 1 if int(outline) < 9 else None
