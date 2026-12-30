"""What each part of a Word file is called, and what the file is about."""

import re

import pytest

from app.chunks import make_chunks
from app.reports import Unreadable
from app.word_places import read_word
from tests.make_docx import make_docx, p, table

NEW_PAGE = "<w:r><w:lastRenderedPageBreak/></w:r>"


def places(*body, **options) -> list[tuple]:
    pages = read_word(make_docx(*body, **options), 100, "a.docx")["pages"]
    return [(page["place"], [block["text"] for block in page["blocks"]]) for page in pages]


def test_pages_are_counted_only_if_word_agrees():
    body = [p("Costs 2026"), p(f"<w:r><w:t>Rent </w:t></w:r>{NEW_PAGE}<w:r><w:t>is 5.</w:t></w:r>")]
    assert places(*body, pages=2) == [
        ("page 1 in Word", ["Costs 2026", "Rent"]),
        ("page 2 in Word", ["is 5."]),
    ]
    for wrong in (3, None):
        assert places(*body, pages=wrong) == [
            ("from “Costs 2026”", ["Costs 2026", "Rent", "is 5."])
        ]


def test_a_table_over_two_pages_is_not_cut():
    rows = table(["", "2026"], ["Rent", "5"], ["Food", "6"]).replace(
        "<w:r><w:t>Food", f"{NEW_PAGE}<w:r><w:t>Food"
    )
    found = places(
        p("Costs 2026"), rows, p("Low."), p(f"{NEW_PAGE}<w:r><w:t>End</w:t></w:r>"), pages=3
    )
    assert [place for place, _ in found] == ["pages 1 to 2 in Word", "page 3 in Word"]


def test_without_pages_a_part_is_named_by_its_heading():
    found = places(
        p("Costs 2026", "Title"), p("All of them."), p("Rent", "H1"), p("Oslo", "H2"), p("It is 5."),
        p("Oslo", "H2"), p("It is 6."),
    )  # fmt: skip
    assert found == [
        ("“Costs 2026”", ["Costs 2026", "All of them."]),
        ("“Oslo”", ["Rent", "Oslo", "It is 5."]),
        ("“Oslo” (2)", ["Oslo", "It is 6."]),
    ]


def test_a_long_part_without_headings_is_named_by_its_first_words():
    many = [
        p(f"Paragraph {n} says that {n} is a number, and then says nothing more.")
        for n in range(200)
    ]
    found = [place for place, _ in places(p("Notes 2026"), *many)]
    assert found[0] == "from “Notes 2026”" and len(set(found)) == len(found) > 2
    assert re.fullmatch(r"from “Paragraph (\d+) says that \1 is”", found[1])


def test_the_headings_above_are_in_every_passage():
    report = read_word(
        make_docx(p("Costs 2026", "Title"), p("Rent", "H1"), p("Oslo", "H2"), p("It is 5."), p("Food", "H1"), p("It is 6.")),
        100,
        "a.docx",
    )  # fmt: skip
    texts = [chunk["text"] for chunk in make_chunks(report)]
    assert any("Rent > Oslo\nOslo\nIt is 5." in text for text in texts)
    assert any("2026, Food\nFood\nIt is 6." in text for text in texts)


@pytest.mark.parametrize(
    ("body", "title", "name", "expected"),
    [
        (
            [p("Travel policy 2026", "Title"), p("Words")],
            "Old title 2019",
            "a.docx",
            ("Travel policy", 2026),
        ),
        ([p("Words of welcome")], "Travel policy 2026", "a.docx", ("Travel policy", 2026)),
        ([p("Travel policy"), p("Since 2019.")], "", "policy_2026.docx", ("Travel policy", 2026)),
    ],
)
def test_what_the_file_is_about(body, title, name, expected):
    report = read_word(make_docx(*body, title=title), 100, name)
    assert (report["subject"], report["year"]) == expected


def test_pictures_are_named_as_not_read_and_an_empty_file_is_refused():
    picture = p("<w:r><w:drawing><a:blip/></w:drawing></w:r>")
    report = read_word(make_docx(p("Costs 2026"), picture), 100, "a.docx")
    assert report["not_read"] == "It has 1 picture or chart. Only the text and tables were read."
    with pytest.raises(Unreadable, match="no text"):
        read_word(make_docx(picture), 100, "a.docx")
