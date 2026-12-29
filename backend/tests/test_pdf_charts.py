"""Which pages of a PDF are worth showing to a model."""

import pypdfium2 as pdfium
import pytest

from app.pdf import read_pdf
from app.pdf_charts import find_chart
from tests.make_pdf import draw, make_pdf


def boxes(color, *shapes):
    """Filled boxes, each as left, bottom, width and height."""
    return color + b" rg\n" + b"\n".join(b"%d %d %d %d re f" % shape for shape in shapes)


BLUE, PALE = b"0.1 0.2 0.7", b"0.93 0.93 0.93"
BARS = boxes(BLUE, (100, 300, 40, 90), (160, 300, 40, 120), (220, 300, 40, 150))
LINE = (
    b"100 300 m 150 340 l 200 330 l 250 390 l 300 380 l 350 420 l 400 410 l 450 460 l 500 450 l S"
)
PIE = b"300 300 m 400 300 l 400 360 360 400 300 400 c 240 400 200 360 200 300 c h f"
PICTURE = b"q 300 0 0 200 100 300 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q"
PHOTO = (  # 256 shades of grey, one for each point
    b"q 300 0 0 200 100 300 cm BI /W 16 /H 16 /CS /G /BPC 8 /F /AHx ID "
    + bytes(range(256)).hex().encode()
    + b"> EI Q"
)
LOGO = b"q 60 0 0 40 100 700 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q"


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        (BARS, "drawn"),
        (boxes(BLUE, (100, 300, 90, 20), (100, 340, 120, 20), (100, 380, 150, 20)), "drawn"),
        (LINE, "drawn"),
        (PIE, "drawn"),
        (PICTURE, "picture"),
        (LOGO, None),
        (PHOTO, None),
        (PHOTO + b"\n" + BARS, "drawn"),
        (b"q 600 0 0 800 0 0 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q", None),  # the background
        # A table: shading behind its rows, a dark row of headings, and lines.
        (boxes(PALE, (50, 300, 200, 14), (50, 328, 300, 14), (50, 356, 400, 14)), None),
        (boxes(BLUE, (50, 400, 200, 14), (250, 400, 100, 14), (350, 400, 100, 14)), None),
        (boxes(b"0 0 0", (50, 300, 200, 1), (50, 320, 300, 1), (50, 340, 400, 1)), None),
        # The shading of every other row of a table, drawn as one shape with many corners.
        (
            PALE + b" rg\n" + b" ".join(b"50 %d 400 14 re" % y for y in (300, 330, 360)) + b" f",
            None,
        ),
        (draw(50, 700, "Only words."), None),
    ],
)
def test_what_seems_to_be_a_chart(page, expected):
    [sheet] = pdfium.PdfDocument(make_pdf([page]))
    assert find_chart(sheet) == expected


def test_the_report_lists_its_pages_with_charts():
    words = draw(50, 700, "Words")
    report = read_pdf(make_pdf([words, words + b"\n" + BARS, PICTURE]), 10)
    assert report["chart_pages"] == [(2, "Words"), (3, None)]


def test_the_words_of_a_chart_include_those_on_their_side():
    side = b"BT /F 10 Tf 0 1 -1 0 120 400 Tm (20.6%) Tj ET"
    [(_, words)] = read_pdf(make_pdf([draw(50, 700, "Margin") + b"\n" + side + b"\n" + BARS]), 10)[
        "chart_pages"
    ]
    assert "20.6%" in words
