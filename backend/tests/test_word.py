"""What is read from a Word file, and what is left out."""

import pytest

from app.word import Word
from app.word_file import WordFile
from tests.make_docx import make_docx, p, table


def read(*body, **parts) -> Word:
    return Word(WordFile(make_docx(*body, **parts)))


def texts(*body, **parts) -> list[str]:
    return [block["text"] for block in read(*body, **parts).blocks]


def run(text: str, about: str = "") -> str:
    return f"<w:r><w:rPr>{about}</w:rPr><w:t>{text}</w:t></w:r>"


def test_headings_have_their_level():
    word = read(p("Costs", "Title"), p("Rent", "H1"), p("Oslo", "H2"), p("Pune", "Mine"), p("Low."))
    assert [block["level"] for block in word.blocks] == [0, 1, 2, 1, None]


@pytest.mark.parametrize(
    ("xml", "expected"),
    [
        (run("The limit is ") + f"<w:del>{run('55').replace('w:t>', 'w:delText>')}</w:del><w:ins>{run('60')}</w:ins>", ["The limit is 60"]),
        (f"<w:moveFrom>{run('Gone')}</w:moveFrom><w:moveTo>{run('Here')}</w:moveTo>", ["Here"]),
        (run("Seen") + run("Hidden", "<w:vanish/>") + run(" too", '<w:vanish w:val="0"/>'), ["Seen too"]),
        (run("100") + run("1", '<w:vertAlign w:val="superscript"/>'), ["100 [1]"]),
        ("<w:r><w:t>a</w:t><w:tab/><w:t>b</w:t><w:br/><w:t>c</w:t><w:noBreakHyphen/><w:t>d</w:t></w:r>", ["a b c-d"]),
        ('<w:r><w:instrText>PAGE 77</w:instrText></w:r>' + run("5"), ["5"]),
        ("<w:hyperlink>" + run("a link") + "</w:hyperlink>", ["a link"]),
    ],
)  # fmt: skip
def test_the_text_is_as_printed_with_all_changes_accepted(xml, expected):
    assert texts(p(xml)) == expected


def test_a_paragraph_whose_end_was_deleted_goes_on():
    assert texts(p("One ", about="<w:rPr><w:del/></w:rPr>"), p("line.")) == ["One line."]


def test_the_table_of_contents_is_left_out():
    assert texts(p("Rent 12", "TOC1"), p("Rent", "H1")) == ["Rent"]


def test_a_note_follows_the_text_that_refers_to_it():
    refer = '<w:r><w:footnoteReference w:id="2"/></w:r>'
    notes = f'<w:footnote w:id="2">{p("Without heating.")}</w:footnote>'
    found = texts(p(run("Rent is 100") + refer), p("Next."), footnotes=notes)
    assert found == ["Rent is 100 [1]", "[1] Without heating.", "Next."]
    in_table = table(["", "2026"], ["Rent", run("100") + refer], ["Food", "50"])
    found = texts(in_table, footnotes=notes)
    assert "| Rent | 100 [1] |" in found[0] and found[1] == "[1] Without heating."


def test_merged_cells_keep_figures_under_their_headings():
    wide, tall = '<w:gridSpan w:val="2"/>', '<w:vMerge w:val="restart"/>'
    [found] = texts(
        table(
            [("Item", tall), ("2026", wide), "2025"],
            [("", "<w:vMerge/>"), "Plan", "Actual", "Actual"],
            ["Pay", "$ 4,210", "(12)", "3,980"],
            [("Total", wide), "7", "8"],
        )
    )
    assert found.split("\n") == [
        "| Item | 2026 Plan | 2026 Actual | 2025 Actual |",
        "| --- | --- | --- | --- |",
        "| Pay | $ 4,210 | (12) | 3,980 |",
        "| Total |  | 7 | 8 |",
    ]


def test_a_deleted_row_and_a_table_in_a_cell():
    deleted = table(["Old", "9"]).replace("<w:tr>", "<w:tr><w:trPr><w:del/></w:trPr>", 1)
    rows = table(["", "2026"], ["New", "5"], ["More", "6"]).replace("</w:tbl>", "")
    [found] = texts(rows + deleted.removeprefix("<w:tbl>"))
    assert "Old" not in found and "| New | 5 |" in found
    inner = f"<w:tbl><w:tr><w:tc>{table(['a', 'b'], ['c', 'd'])}{p('e')}</w:tc><w:tc>{p('f')}</w:tc></w:tr></w:tbl>"
    assert texts(inner) == ["a b c d e f"]


def test_a_text_box_is_read_once_and_pictures_are_counted():
    box = f"<w:txbxContent>{p('In a box')}</w:txbxContent>"
    twice = f"<mc:AlternateContent><mc:Choice>{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback></mc:AlternateContent>"
    word = read(
        p(run("Before") + f"<w:r>{twice}</w:r>"), p("<w:r><w:drawing><a:blip/></w:drawing></w:r>")
    )
    assert [block["text"] for block in word.blocks] == ["Before", "In a box"]
    assert word.pictures == 1


def test_list_items_have_their_number():
    level = '<w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl>'
    numbering = f'<w:abstractNum w:abstractNumId="0">{level}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    item = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
    assert texts(p("Ask.", about=item), p("Go.", about=item), numbering=numbering) == [
        "1. Ask.",
        "2. Go.",
    ]
