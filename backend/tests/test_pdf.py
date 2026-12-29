"""PDF pages to text and tables, and what a PDF says it is about."""

import base64
import io

import pytest
from PIL import Image

from app.chunks import make_chunks
from app.pdf import DAMAGED, NEEDS_PASSWORD, NO_TEXT, read_pdf
from app.reports import Unreadable, find_problems
from tests.make_pdf import LOCKED, make_pdf
from tests.test_pdf_blocks import rows


def test_a_table_over_two_pages_keeps_its_headings():
    first = rows(
        ("(in millions)",), ("Item", "2026", "2025"), ("Rent", "10", "20"), ("Power", "30", "40")
    )
    second = rows(("Water", "50", "60"), ("Total", "90", "120"))
    chunks = make_chunks(read_pdf(make_pdf([first, second], title="Costs of the office"), 100))
    assert "| Item | 2026 | 2025 |" in chunks[-1]["text"]
    assert "in millions" in chunks[-1]["text"]


def test_headers_footers_and_page_numbers():
    pages = [
        [(50, 780, "Office report"), (50, 700, f"Words of page {word}."), (300, 20, str(number))]
        for number, word in enumerate(["one", "two", "three", "four"], start=7)
    ]
    report = read_pdf(make_pdf(pages), 100)
    assert [(p["index"], p["printed_page"]) for p in report["pages"]] == [
        (1, 7),
        (2, 8),
        (3, 9),
        (4, 10),
    ]
    assert [b["text"] for p in report["pages"] for b in p["blocks"]] == [
        f"Words of page {word}." for word in ("one", "two", "three", "four")
    ]


def test_a_lone_number_at_the_end_is_not_a_page_number():
    [page] = read_pdf(make_pdf([[(50, 700, "Sales grew."), (50, 400, "90")]]), 10)["pages"]
    assert (page["printed_page"], page["blocks"][-1]["text"]) == (None, "90")


def test_last_rows_that_look_alike_are_not_footers():
    pages = [
        rows(("Item", "2026", "2025"), ("Rent", "1", "2"), ("Total", str(n), "4"))
        for n in (5, 6, 7)
    ]
    assert all(
        "Total" in page["blocks"][-1]["text"] for page in read_pdf(make_pdf(pages), 100)["pages"]
    )


@pytest.mark.parametrize(
    ("title", "cover", "expected"),
    [
        ("Acme annual report 2026", [], ("Acme", "Annual report", "2026")),
        ("Acme - Annual Review 2025", [], ("Acme", "Annual review", "2025")),
        ("Travel policy 2025 Q3", [], ("Travel policy", "Report", "2025 Q3")),
        (
            "Annual report 2026",
            [(50, 700, "Blue Lamp plc", 20)],
            ("Blue Lamp plc", "Annual report", "2026"),
        ),
        ("scan_004.pdf", [(50, 700, "Safety rules 2024", 24)], ("Safety rules", "Report", "2024")),
        (
            "",
            [
                (50, 700, "FORM 10-K", 20),
                (50, 650, "For the fiscal year ended June 30, 2026"),
                (50, 600, "ACME CORP"),
            ],
            ("ACME CORP", "10-K", "2026"),
        ),
        (
            "",
            [
                (50, 700, "FORM 10-Q", 20),
                (50, 650, "For the quarterly period ended June 30, 2026"),
                (50, 600, "ACME CORP"),
            ],
            ("ACME CORP", "10-Q", "2026-06-30"),
        ),
        ("Annual report 2026", [], (None, "Annual report", "2026")),
    ],
)
def test_what_a_pdf_is_about(title, cover, expected):
    report = read_pdf(make_pdf([[*cover, (50, 100, "Some words.", 8)]], title=title), 100)
    assert (report["subject"], report["report_type"], report["period"]) == expected
    assert bool(find_problems(report)) == (expected[0] is None)


@pytest.mark.parametrize(
    ("file", "reason"),
    [
        (make_pdf([b"0.5 g 50 50 400 400 re f"]), NO_TEXT),
        (make_pdf([[(50, 700, "Secret")]], extra=LOCKED), NEEDS_PASSWORD),
        (b"%PDF-1.4\nnothing more", DAMAGED),
        (
            make_pdf([[(50, 700, "Words")]] * 3),
            "It has 3 pages, and the most that can be read is 2.",
        ),
    ],
)
def test_what_cannot_be_read_says_why(file, reason):
    with pytest.raises(Unreadable, match=reason[:40]):
        read_pdf(file, 2)


def test_each_page_has_a_picture():
    [first, second] = read_pdf(make_pdf([[(50, 700, "One")], [(50, 700, "Two")]]), 10)["pictures"]
    picture = Image.open(io.BytesIO(base64.b64decode(first)))
    assert picture.format == "PNG" and picture.width > 800
    assert first != second
