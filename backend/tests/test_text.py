"""Text files: how they are decoded, cut into parts, and named by their lines."""

import pytest

from app.chunks import make_chunks
from app.reports import Unreadable
from app.text import PART_LINES, read_text

COLUMNS = "Costs in 2026        Oslo     Pune\nRent               96,400   41,000\nTravel              2,750      900"


def read(text: str, name="notes.txt", encoding="utf-8") -> dict:
    return read_text(text.encode(encoding), 100, name)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_usual_encodings_are_read(encoding):
    report = read("Café costs 2026\r\n\r\nA coffee is €3.", encoding=encoding)
    assert [b["text"] for b in report["pages"][0]["blocks"]] == [
        "Café costs 2026",
        "A coffee is €3.",
    ]
    assert (report["subject"], report["year"]) == ("Café costs", 2026)


@pytest.mark.parametrize(
    "content", [b"\x89PNG\r\n\x1a\n\x00\x00", b"MZ\x90\x00\x03", b"", b" \n\f\n"]
)
def test_other_files_and_empty_ones_are_refused(content):
    with pytest.raises(Unreadable):
        read_text(content, 100, "notes.txt")


def test_columns_made_with_spaces_stay_as_they_are():
    report = read(f"Office costs 2026\n\n{COLUMNS}")
    [chunk] = make_chunks(report)
    assert COLUMNS in chunk["text"] and chunk["kind"] == "text"
    long = "\n".join(f"Row {n}   {n},000     {n + 1},000" for n in range(1, 400))
    for chunk in make_chunks(read(f"Office costs 2026\n\n{long}")):
        assert set(chunk["text"].split("\n")[1:]) <= {"Office costs 2026", *long.split("\n")}


def test_each_part_is_named_by_its_own_lines():
    lines = [f"Line {n} says {n}." if n % 7 else "" for n in range(1, 200)]
    lines[0] = "Diary 2026"
    pages = read("\n".join(lines))["pages"]
    seen = []
    for page in pages:
        first, last = map(int, page["place"].removeprefix("lines ").split(" to "))
        assert last - first < PART_LINES and page["printed_page"] is None
        words = [line for b in page["blocks"] for line in b["text"].split("\n")]
        assert (words[0], words[-1]) == (lines[first - 1], lines[last - 1])
        seen += words
    assert seen == [line for line in lines if line]


def test_a_very_long_line_is_a_part_of_its_own():
    pages = read("\n".join(["Diary 2026", "word " * 2000, "The end."]))["pages"]
    assert [page["place"] for page in pages] == ["line 1", "line 2", "line 3"]


def test_page_marks_are_real_pages():
    pages = read("Diary 2026\fSecond page\f")["pages"]
    assert [(page["index"], page["place"]) for page in pages] == [(1, None), (2, None)]


def test_a_file_that_is_too_long_is_refused():
    with pytest.raises(Unreadable, match="too long"):
        read_text(b"A line.\n" * 1000, 3, "notes.txt")
    with pytest.raises(Unreadable, match="too long"):
        read_text(b"word " * 3000, 3, "notes.txt")


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        (
            "travel_policy_2025.txt",
            "Travel policy\nSince 2019 the rules are strict.",
            ("Travel policy", 2025),
        ),
        ("a.txt", "Safety handbook 2024\nChanged in 2026.", ("Safety handbook", 2024)),
        ("Staff survey 2026.txt", "We asked everyone. " * 20, ("Staff survey", 2026)),
        ("notes.txt", "Garden rules", ("Garden rules", None)),
    ],
)
def test_what_a_text_file_is_about(name, text, expected):
    report = read(text, name)
    assert (report["subject"], report["year"]) == expected
