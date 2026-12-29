"""Tables and paragraphs of a PDF page."""

import pypdfium2 as pdfium

from app.pdf_blocks import read_blocks
from app.pdf_lines import in_reading_order, read_letters
from tests.make_pdf import make_pdf


def rows(*lines, top=700, columns=(50, 300, 400)):
    """Lines of cells, one under the other. An empty cell is not printed."""
    return [
        (left, top - 14 * number, text)
        for number, line in enumerate(lines)
        for left, text in zip(columns, line, strict=False)
        if text
    ]


def blocks(page):
    [sheet] = pdfium.PdfDocument(make_pdf([page]))
    found = read_blocks(in_reading_order(read_letters(sheet)))
    return [(block["type"], block["text"]) for block in found]


def test_a_table_without_lines():
    page = rows(
        ("Results", ""),
        ("(in millions)", ""),
        ("", "2026", "2025"),
        ("Revenue:", ""),
        ("Net sales", "$ 1,234", "$ 1,100"),
        ("Loss on sale", "(56)", "-"),
        ("Total", "$ 1,178", "$ 1,100"),
    )
    [title, units, table] = blocks(page)
    assert (title[1], units[1]) == ("Results", "(in millions)")
    assert table == (
        "table",
        "|  | 2026 | 2025 |\n| --- | --- | --- |\n| Revenue: |  |  |\n| Net sales | $1,234 | $1,100 |\n"
        + "| Loss on sale | (56) | - |\n| Total | $1,178 | $1,100 |",
    )


def test_a_figure_between_two_columns_is_not_guessed():
    page = rows(("Item", "2026", "2025"), ("Rent", "100,000,000", "200"), ("Power", "300", "400"))
    page += [(330, 700 - 14 * 3, "500,000,000,000,000,000"), (50, 700 - 14 * 3, "Water")]
    found = blocks(page)
    assert {kind for kind, _ in found} == {"text"}
    assert ("text", "Rent 100,000,000 200") in found


def test_each_column_has_its_own_margin():
    narrow, wide = (
        "a short line of a narrow column",
        "a much longer line of the wide column beside it",
    )
    page = [(50, 700 - 12 * n, narrow) for n in range(4)]
    page += [(260, 700 - 12 * n, wide) for n in range(4)]
    assert blocks(page) == [("text", " ".join([narrow] * 4)), ("text", " ".join([wide] * 4))]


def test_titles_in_the_middle_stay_apart():
    # The name of a statement is only found on a line of its own.
    page = [(200, 700, "Acme and Subsidiaries"), (190, 690, "Consolidated Balance Sheets")]
    page += [(50, 650, "Total assets"), (400, 650, "120"), (450, 650, "110")]
    page += [(50, 638, "Total debt"), (400, 638, "20"), (450, 638, "10")]
    assert [text for _, text in blocks(page)][:2] == [page[0][2], page[1][2]]


def test_lines_of_text_become_paragraphs():
    long = "This line of text goes on and on until it is close to the right edge of the page"
    page = [(50, 700, long), (50, 688, "and ends here."), (50, 676, long), (50, 664, "A new end.")]
    page += [(50, 600, "Next steps")]
    assert blocks(page) == [
        ("text", f"{long} and ends here."),
        ("text", f"{long} A new end."),
        ("text", "Next steps"),
    ]
