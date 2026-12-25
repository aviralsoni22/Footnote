from app.ask import cited_ids
from app.chunks import TEXT_LIMIT, count_tokens, embedding_pieces, make_chunks, statement_name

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


def test_main_statements_are_named_only_when_the_title_stands_alone():
    table = "\n|  | 2026 |\n| --- | --- |\n| Total assets | 5 |"
    assert statement_name("Acme\nCONSOLIDATED BALANCE SHEETS" + table) == "balance sheet"
    assert statement_name("Acme\nCASH FLOWS STATEMENTS" + table) == "cash flow statement"
    assert statement_name("Acme\nIncome Statements" + table) == "income statement"
    assert statement_name("See the consolidated balance sheets for details." + table) is None
    assert statement_name("Acme\nStatements of Comprehensive Income" + table) is None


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
