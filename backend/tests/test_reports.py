"""Tests use small made-up HTML, so they run without the real reports."""

import json

import pytest
from lxml import etree

from app.reports import main, read_pages, read_report, read_table
from app.rules import RULES

PAGE_BREAK = '<hr style="page-break-after:always"/>'
RAISED = 'style="font-size:6pt;position:relative;top:-3.5pt"'


def pages_of(html):
    return read_pages(etree.fromstring(f"<body>{html}</body>"), RULES["sections"]["item"])


def table_lines(rows):
    [block] = read_table(etree.fromstring(f"<table>{rows}</table>"))
    assert block["type"] == "table"
    return block["text"].split("\n")


def test_pages_get_index_and_printed_number():
    pages = pages_of(
        f"<div>Cover</div>{PAGE_BREAK}"
        f"<div>Hello</div><div>Acme Inc. | 2026 Form 10-K | 1</div>{PAGE_BREAK}"
        f"<p>PART I</p><p>Item 1</p><p>World</p><p>2</p>{PAGE_BREAK}"
        "<div>Signed in 2026</div>"
    )
    assert [(p["index"], p["printed_page"]) for p in pages] == [
        (1, None),
        (2, 1),
        (3, 2),
        (4, None),
    ]
    assert [b["text"] for b in pages[2]["blocks"]] == ["World"]


def test_sections_follow_item_headings_and_never_go_back():
    pages = pages_of(
        "<div>Intro</div><div>Item 1A. Risk Factors</div><div>Risky</div>"
        f"{PAGE_BREAK}<div>ITEM 7. MANAGEMENT’S DISCUSSION</div>"
        "<div>Item 1A. Risk Factors</div><div>Item 8 is discussed later.</div>"
    )
    sections = [b["section"] for p in pages for b in p["blocks"]]
    assert sections == [None, "Item 1A", "Item 1A", "Item 7", "Item 7", "Item 7"]


def test_layout_table_heading_is_text_and_sets_section():
    [page] = pages_of("<table><tr><td>ITEM 3.</td><td>LEGAL PROCEEDINGS</td></tr></table>")
    assert page["blocks"] == [
        {"type": "text", "text": "ITEM 3. LEGAL PROCEEDINGS", "section": "Item 3"}
    ]


def test_symbols_merge_and_spacers_disappear():
    lines = table_lines(
        "<tr><td></td><td></td><td colspan='3'>2026</td><td></td><td colspan='3'>2025</td></tr>"
        "<tr><td>Sales</td><td></td><td>$</td><td>1,234</td><td></td><td></td>"
        "<td>$</td><td>999</td><td></td></tr>"
        "<tr><td>Loss</td><td></td><td colspan='2'>(56</td><td>)</td><td></td>"
        "<td></td><td>(7</td><td>)</td></tr>"
        "<tr><td>Change</td><td></td><td colspan='2'>(5</td><td>)%</td><td></td>"
        "<td></td><td>12</td><td>%</td></tr>"
    )
    assert lines == [
        "|  | 2026 | 2025 |",
        "| --- | --- | --- |",
        "| Sales | $1,234 | $999 |",
        "| Loss | (56) | (7) |",
        "| Change | (5)% | 12% |",
    ]


def test_spanning_heading_applies_to_each_column_and_labels_stay_in_body():
    lines = table_lines(
        "<tr><td>(In millions)</td><td colspan='2'>Years Ended</td></tr>"
        "<tr><td></td><td>2026</td><td>2025</td></tr>"
        "<tr><td>Revenue:</td><td></td><td></td></tr>"
        "<tr><td>Product</td><td>5</td><td>—</td></tr>"
    )
    assert lines == [
        "| (In millions) | Years Ended 2026 | Years Ended 2025 |",
        "| --- | --- | --- |",
        "| Revenue: |  |  |",
        "| Product | 5 | — |",
    ]


def test_tall_cells_push_later_rows_to_the_right():
    lines = table_lines(
        "<tr><td></td><td rowspan='2'>Units</td><td colspan='2'>Square Feet</td></tr>"
        "<tr><td></td><td>Total</td><td>Average</td></tr>"
        "<tr><td>Stores</td><td>10</td><td>500</td><td>50</td></tr>"
    )
    assert lines[0] == "|  | Units | Square Feet Total | Square Feet Average |"
    assert lines[2] == "| Stores | 10 | 500 | 50 |"


def test_dates_are_headings_not_values():
    lines = table_lines(
        "<tr><td></td><td>1/31/2021</td><td>2031-2035</td></tr>"
        "<tr><td>Acme</td><td>100.00</td><td>5</td></tr>"
    )
    assert lines[0] == "|  | 1/31/2021 | 2031-2035 |"


def test_footnote_mark_does_not_join_the_number():
    lines = table_lines(
        "<tr><td></td><td>2026</td></tr>"
        f"<tr><td>Volume</td><td>100<span {RAISED}>1</span></td></tr>"
        f"<tr><td>Price</td><td>7</td><td><span {RAISED}>(2)</span></td></tr>"
        f"<tr><td>iPhone<span {RAISED}>®</span></td><td>8</td></tr>"
    )
    assert lines[2:] == ["| Volume | 100 [1] |", "| Price | 7 [2] |", "| iPhone® | 8 |"]


def test_units_note_above_the_table_is_attached():
    [page] = pages_of(
        "<div>BALANCE SHEETS</div><div>(In millions)</div>"
        "<table><tr><td></td><td>2026</td></tr><tr><td>Cash</td><td>5</td></tr></table>"
    )
    assert page["blocks"][-1]["note"] == "(In millions)"


def test_hidden_content_is_skipped():
    [page] = pages_of("<div style='display: none'>secret</div><div>shown</div>")
    assert [b["text"] for b in page["blocks"]] == ["shown"]


REPORT = """<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
 xmlns:xbrli="http://www.xbrl.org/2003/instance"><body>
<div style="display:none"><ix:header>
<ix:nonNumeric name="dei:DocumentFiscalYearFocus" contextRef="c1">2026</ix:nonNumeric>
<xbrli:context id="c1"><xbrli:period><xbrli:startDate>2025-07-01</xbrli:startDate>
<xbrli:endDate>2026-06-30</xbrli:endDate></xbrli:period></xbrli:context></ix:header></div>
<div>Form <ix:nonNumeric name="dei:DocumentType" contextRef="c1">10-K</ix:nonNumeric></div>
<div><ix:nonNumeric name="dei:EntityRegistrantName" contextRef="c1">Acme Inc.</ix:nonNumeric></div>
<div><ix:nonNumeric name="dei:TradingSymbol" contextRef="c1">ACME</ix:nonNumeric></div>
</body></html>"""


def test_subject_details_come_from_xbrl_not_the_file_name(tmp_path):
    path = tmp_path / "10-K.html"
    path.write_text(REPORT, encoding="utf-8")
    report = read_report(path.name, path.read_bytes())
    pages = report.pop("pages")
    assert report == {
        "source": "10-K.html",
        "subject": "Acme Inc.",
        "code": "ACME",
        "report_type": "10-K",
        "year": 2026,
        "period": "2026",
        "period_end": "2026-06-30",
    }
    assert pages[0]["blocks"][0]["text"] == "Form 10-K"


def test_command_writes_json_and_reports_a_cut_off_file(tmp_path, capsys):
    folder = tmp_path / "reports"
    folder.mkdir()
    (folder / "good.htm").write_text(REPORT, encoding="utf-8")
    (folder / "cut.htm").write_text(REPORT[:-40], encoding="utf-8")
    assert main(folder) == 1
    output = capsys.readouterr().out
    assert "cut.htm: FAILED" in output
    assert "ACME 2026-06-30: 1 pages" in output
    saved = json.loads((tmp_path / "parsed" / "acme-2026-06-30.json").read_text(encoding="utf-8"))
    assert saved["subject"] == "Acme Inc."


def test_truncated_file_raises(tmp_path):
    path = tmp_path / "cut.htm"
    path.write_text(REPORT[:-40], encoding="utf-8")
    with pytest.raises(etree.XMLSyntaxError):
        read_report(path.name, path.read_bytes())


def tagged_table(*names):
    rows = "".join(
        f'<tr><td>Row</td><td><nonFraction name="g:{n}">5</nonFraction></td></tr>' for n in names
    )
    return f"<table><tr><td></td><td>2026</td></tr>{rows}</table>"


def test_statements_are_found_by_official_tags_whatever_their_titles():
    pages = pages_of(
        "<div>Statements of Operations and Comprehensive Loss</div>"
        + tagged_table("Revenues", "NetIncomeLoss", "EarningsPerShareBasicAndDiluted")
        + "<div>Statements of Financial Position</div>"
        + tagged_table("Assets", "LiabilitiesAndStockholdersEquity")
        + "<div>Earnings per share, a note that repeats two figures</div>"
        + tagged_table("NetIncomeLoss", "EarningsPerShareBasicAndDiluted")
    )
    tables = [b for p in pages for b in p["blocks"] if b["type"] == "table"]
    assert [b.get("statement") for b in tables] == ["income statement", "balance sheet", None]
    assert all("tags" not in block for block in tables)


def test_a_corrected_report_does_not_overwrite_the_original(tmp_path, capsys):
    folder = tmp_path / "reports"
    folder.mkdir()
    (folder / "a.htm").write_text(REPORT, encoding="utf-8")
    (folder / "b.htm").write_text(REPORT.replace(">10-K<", ">10-K/A<"), encoding="utf-8")
    assert main(folder) == 0
    saved = sorted(path.name for path in (tmp_path / "parsed").iterdir())
    assert saved == ["acme-2026-06-30-a.json", "acme-2026-06-30.json"]
    lines = capsys.readouterr().out.splitlines()
    assert "no balance sheet found by its tags" in lines[0]
    assert "by its tags" not in lines[1]
