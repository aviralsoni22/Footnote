"""Letters to lines, and columns of text in the right order."""

import pypdfium2 as pdfium

from app.pdf_lines import in_reading_order, read_letters
from tests.make_pdf import make_pdf


def read(page):
    [sheet] = pdfium.PdfDocument(make_pdf([page]))
    return in_reading_order(read_letters(sheet))


def cells(page):
    return [[text for *_, text in line.cells] for line in read(page)]


def test_words_and_cells_come_from_the_gaps():
    assert cells([(50, 700, "Net sales"), (300, 700, "$ 1,234"), (400, 700, "(56)")]) == [
        ["Net sales", "$1,234", "(56)"]
    ]


def test_a_currency_sign_far_from_its_amount_is_joined_to_it():
    assert cells([(50, 700, "Net sales"), (300, 700, "$"), (340, 700, "1,234")]) == [
        ["Net sales", "$1,234"]
    ]


def test_amounts_that_almost_touch_stay_apart():
    assert cells([(50, 700, "Sales"), (300, 700, "7% $178 (2)")]) == [
        ["Sales", "7%", "$178", "(2)"]
    ]


def test_a_raised_footnote_mark_is_not_part_of_the_amount():
    # "100" with note 1 must not become 1001.
    assert cells([(50, 700, "Sales"), (300, 700, "100"), (317, 705, "1", 5)]) == [
        ["Sales", "100 [1]"]
    ]


def test_a_table_beside_labels_is_not_two_columns():
    page = [
        (50, 700 - 12 * n, f"A long label for the row number {n}, longer still") for n in range(4)
    ]
    page += [(400, 700 - 12 * n, f"{n},000") for n in range(4)]
    assert cells(page)[0] == ["A long label for the row number 0, longer still", "0,000"]


def test_text_printed_across_the_page_is_left_out():
    watermark = b"BT /F 60 Tf 0.7 0.7 -0.7 0.7 100 200 Tm (DRAFT) Tj ET\n"
    text = b"BT /F 10 Tf 50 700 Td (Net sales rose) Tj ET"
    assert cells(watermark + text) == [["Net sales rose"]]


def test_a_page_printed_on_its_side_is_read():
    page = b"\n".join(
        b"BT /F 10 Tf 0 1 -1 0 %d 50 Tm (%s) Tj ET" % (100 + 12 * n, word)
        for n, word in enumerate([b"first line", b"second line"])
    )
    assert cells(page) == [["first line"], ["second line"]]
