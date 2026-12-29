import pytest

from app.ask import cited_ids
from app.chunks import TEXT_LIMIT, count_tokens, embedding_pieces, is_statement, make_chunks
from app.rules import STATEMENTS

TABLE = "|  | 2026 | 2025 |\n| --- | --- | --- |\n| Cash | $5 | $4 |"
UNLABELLED = "|  |  |  |\n| --- | --- | --- |\n| Debt | $9 | $8 |"


def text(value, section="Item 8"):
    return {"type": "text", "text": value, "section": section}


def table(value, note=None):
    return {"type": "table", "text": value, "note": note, "section": "Item 8"}


def chunks_of(*pages, report_type="10-K"):
    return make_chunks(
        {
            "subject": "Acme Inc.",
            "code": "ACME",
            "year": 2026,
            "period": "2026",
            "report_type": report_type,
            "pages": [
                {"index": i, "printed_page": i + 10, "blocks": blocks}
                for i, blocks in enumerate(pages, start=1)
            ],
        }
    )


def test_text_chunks_stay_short_and_on_one_page():
    long = "The subject sells many different things. " * 120
    chunks = chunks_of([text(long)], [text("Next page.")])
    assert len(chunks) > 2
    assert all(count_tokens(c["text"].split("\n", 1)[1]) <= TEXT_LIMIT for c in chunks)
    assert [c["page_index"] for c in chunks if "Next page." in c["text"]] == [2]
    kept = " ".join(c["text"].split("\n", 1)[1] for c in chunks[:-1])
    assert kept.split() == long.split()


def test_chunk_details_and_ids():
    chunks = chunks_of([text("Risks.", "Item 1A"), text("Cash is below.")], [text("More.")])
    assert [c["id"] for c in chunks] == ["ACME-2026-1-1", "ACME-2026-1-2", "ACME-2026-2-1"]
    first = chunks[0]
    assert (first["section"], first["page_index"], first["printed_page"]) == ("Item 1A", 1, 11)
    assert first["text"] == "Acme Inc. (ACME), fiscal year 2026, Item 1A\nRisks."


def test_table_is_one_chunk_with_heading_and_units():
    chunks = chunks_of([text("BALANCE SHEETS"), table(TABLE, "(In millions)")])
    assert chunks[1]["kind"] == "table"
    assert chunks[1]["text"].split("\n")[1:3] == ["BALANCE SHEETS", "(In millions)"]
    assert TABLE in chunks[1]["text"]


def test_continued_table_inherits_headings_and_units_even_on_the_next_page():
    chunks = chunks_of([table(TABLE, "(In millions)")], [table(UNLABELLED)])
    assert "|  | 2026 | 2025 |" in chunks[1]["text"]
    assert "(In millions)" in chunks[1]["text"]
    assert "inherited from the table above" in chunks[1]["text"]


def test_separate_or_different_tables_do_not_inherit():
    after_text = chunks_of([table(TABLE), text("Debt is separate."), table(UNLABELLED)])
    assert "2026 |" not in after_text[-1]["text"]
    narrower = chunks_of([table(TABLE), table("|  |  |\n| --- | --- |\n| Debt | $9 |")])
    assert "2026 |" not in narrower[-1]["text"]


def test_long_table_is_embedded_in_groups_that_cover_every_row():
    rows = "\n".join(f"| Product {n} | ${n},000 | ${n},500 |" for n in range(1, 200))
    [chunk] = chunks_of([table(f"|  | 2026 | 2025 |\n| --- | --- | --- |\n{rows}")])
    pieces = embedding_pieces(chunk, 450)
    assert len(pieces) > 1
    assert all(count_tokens(piece) <= 450 for piece in pieces)
    assert all("Acme" in piece and "2026 2025" in piece for piece in pieces)
    lines = [line for piece in pieces for line in piece.split("\n")]
    assert all(f"Product {n} ${n},000 ${n},500" in lines for n in range(1, 200))


def test_table_within_the_limit_is_embedded_whole():
    [chunk] = chunks_of([table(TABLE)])
    [piece] = embedding_pieces(chunk, 8000)
    assert "2026 2025" in piece
    assert "Cash $5 $4" in piece


@pytest.mark.parametrize(
    ("title", "rows", "name"),
    [
        ("CONSOLIDATED BALANCE SHEETS", ["Cash"], "balance sheet"),
        ("CASH FLOWS STATEMENTS", ["Cash"], "cash flow statement"),
        ("Income Statements", ["Cash"], "income statement"),
        ("See the consolidated balance sheets for details.", ["Total assets", "Net assets"], None),
        ("Statements of Comprehensive Income", ["Sales", "Net income"], None),
        # With more words after the title, the usual rows must be there too.
        ("Balance sheet as at 31 May 2026", ["Total assets", "Total equity"], "balance sheet"),
        ("Income statement, continued", ["Revenue", "Profit for the year"], "income statement"),
        ("Income statement effect of leases", ["Rent", "Interest"], None),
        # Key figures have no official tag, so they always need the rows.
        ("Key figures (consolidated)", ["Sales", "Net profit"], "key figures"),
        ("Financial highlights", ["Total revenue", "Operating income"], "key figures"),
        ("Key figures", ["Employees", "Sales"], None),
    ],
)
def test_a_main_table_is_known_by_its_title_and_rows(title, rows, name):
    text = f"Acme\n{title}\n|  | 2026 |\n| --- | --- |\n" + "\n".join(f"| {r} | 5 |" for r in rows)
    assert [n for n, rule in STATEMENTS.items() if is_statement(text, rule)] == [name] * bool(name)


def test_the_longest_of_several_tables_is_the_main_one():
    long = TABLE + "\n| Debt | $1 | $2 |"
    chunks = chunks_of([text("Balance sheet"), table(TABLE)], [text("Balance sheet"), table(long)])
    assert [c["statement"] for c in chunks if c["kind"] == "table"] == [None, "balance sheet"]


def test_tags_decide_the_statement_and_titles_are_only_a_fallback():
    tagged = table(TABLE) | {"statement": "balance sheet"}
    chunks = chunks_of(
        [text("Statements of Financial Position"), tagged],
        [text("Balance sheets"), table(TABLE)],  # a second table with the usual title
        [text("Income statements"), table(TABLE)],  # no table was tagged as this one
    )
    found = [c["statement"] for c in chunks if c["kind"] == "table"]
    assert found == ["balance sheet", None, "income statement"]


def test_a_corrected_report_has_its_own_ids_and_says_what_it_is():
    [chunk] = chunks_of([text("Risks.", "Item 1A")], report_type="10-K/A")
    assert (chunk["id"], chunk["report_type"]) == ("ACME-2026A-1-1", "10-K/A")
    assert "corrected report (10-K/A)" in chunk["text"]
    assert cited_ids(f"True [{chunk['id']}, ACME-2026-1-1].") == ["ACME-2026A-1-1", "ACME-2026-1-1"]
