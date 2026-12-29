"""The app is not made for one company, country or kind of report."""

import json
import re
from pathlib import Path

import pytest

from app.ask import check_answer
from app.calculator import CalculationError, calculate
from app.chunks import make_chunks
from app.database import Library
from app.reports import find_problems, read_report, short_code
from app.rules import REPORT_TYPES
from app.search import SearchIndex
from tests.test_database import SETTINGS, database, owner, pool  # noqa: F401, they are fixtures
from tests.test_upload import add

ROOT = Path(__file__).resolve().parents[2]

HANDBOOK = """<html><head><title>Lab safety handbook</title></head><body>
<p>Wear goggles near the laser. Report a spill to the duty officer.</p></body></html>"""

QUARTER = """<html><head><title>Nordlys Énergie interim report Q2 2026</title></head><body>
<p>Income statement</p><p>(in € millions)</p>
<table><tr><td></td><td>2026</td><td>2025</td></tr>
<tr><td>Revenue</td><td>€1,250</td><td>€1,000</td></tr>
<tr><td>Margin</td><td>12.5%</td><td>10.0%</td></tr>
<tr><td>Loss from hedging</td><td>(40)</td><td>(25)</td></tr></table></body></html>"""

# Official tags from outside the US, on a kind of report that rules.json does not list.
FOREIGN = """<html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body>
<ix:nonNumeric name="dei:EntityRegistrantName">Kawa &amp; Söhne AG</ix:nonNumeric>
<ix:nonNumeric name="dei:DocumentType">20-F</ix:nonNumeric>
<ix:nonNumeric name="dei:DocumentFiscalYearFocus">2026</ix:nonNumeric>
<table><tr><td>EUR million</td><td>2026</td></tr>
<tr><td>Assets</td><td><ix:nonFraction name="ifrs-full:Assets">900</ix:nonFraction></td></tr>
<tr><td>Total</td><td><ix:nonFraction name="ifrs-full:EquityAndLiabilities">900</ix:nonFraction></td>
</tr></table></body></html>"""


def read(text):
    report = read_report("file.html", text.encode())
    return report, SearchIndex(make_chunks(report)).chunks


def test_a_document_that_is_not_about_money_and_has_no_year():
    report, chunks = read(HANDBOOK)
    assert find_problems(report) == []
    assert (report["code"], report["year"], report["period"]) == ("LAB.SAFETY.HANDBOOK", None, "")
    assert chunks[0]["text"].startswith("Lab safety handbook (LAB.SAFETY.HANDBOOK)\nWear goggles")
    index = SearchIndex(chunks)
    assert index.search("Who do I tell about a spill?", mode="keyword") == chunks
    assert index.describe(report["code"]) == "Report"
    _, warnings = check_answer(f"Tell the duty officer [{chunks[0]['id']}].", chunks)
    assert warnings == []


def test_a_quarterly_report_in_another_currency():
    report, chunks = read(QUARTER)
    assert (report["subject"], report["period"]) == ("Nordlys Énergie interim report", "2026 Q2")
    table = chunks[-1]
    assert table["statement"] == "income statement"
    assert "2026Q2" in table["id"]

    def figure(value, year, unit="€ millions"):
        return {
            "label": "revenue",
            "value": value,
            "unit": unit,
            "period": year,
            "id": table["id"],
        }

    result = calculate("difference", [figure("1,250", "2026"), figure("1,000", "2025")], chunks)
    assert "€250 million higher" in result.sentence
    with pytest.raises(CalculationError, match="amounts in €, not \\$"):
        calculate("sum", [figure("1,250", "2026", "$ millions"), figure("1,000", "2025")], chunks)


def test_a_company_and_a_type_of_report_the_code_has_never_seen():
    report, chunks = read(FOREIGN)
    assert find_problems(report) == []
    assert report["report_type"] not in REPORT_TYPES
    assert (report["code"], chunks[-1]["statement"]) == ("KAWA.SÖHNE.AG", "balance sheet")
    # Typed without the accent, and without the ending of the company's name.
    assert SearchIndex(chunks).codes_named_in("What did Kawa & Sohne own?") == {"KAWA.SÖHNE.AG"}
    _, warnings = check_answer(f"The 20-F gives assets of 900 [{chunks[-1]['id']}].", chunks)
    assert warnings == []


def test_all_three_can_be_uploaded_and_searched(owner, pool, tmp_path):  # noqa: F811
    path = tmp_path / "file.html"
    for text, question in (
        (HANDBOOK, "Who hears about a spill?"),
        (QUARTER, "Loss from hedging?"),
        (FOREIGN, "Kawa assets?"),
    ):
        path.write_text(text, encoding="utf-8")
        report_id, state, _ = add(owner, path)
        assert state == "Ready"
        chosen = Library(pool, "employee", SETTINGS).choose_all()
        assert report_id in {p["report_id"] for p in chosen.search(question, mode="keyword")}


def test_two_quarters_do_not_replace_each_other(owner, tmp_path):  # noqa: F811
    path = tmp_path / "file.html"
    for quarter in ("Q1", "Q2"):
        path.write_text(QUARTER.replace("Q2", quarter), encoding="utf-8")
        add(owner, path)
    marks = owner.execute("select distinct decimal_mark from reports where code like 'NORDLYS%'")
    assert marks.fetchall() == [(".",)]
    rows = owner.execute("select period from reports where code like 'NORDLYS%' order by period")
    assert rows.fetchall() == [("2026 Q1",), ("2026 Q2",)]


def test_long_titles_that_start_alike_get_different_codes():
    codes = {
        short_code(f"Quarterly sales report for the {side} region") for side in ("north", "south")
    }
    assert len(codes) == 2
    assert all(len(code) <= 20 for code in codes)


# ---------- Nothing is hard-coded ----------

DATA_FILES = ("rules.json", "demo.json")
US_ONLY = (
    r"\bSEC\b(?!-fetch-site)|\bfilings?\b|\btickers?\b|\bfiscal\b|\b10-[KQ]\b|\bdei:|\bus-gaap\b"
)


def test_no_company_report_type_or_group_is_named_in_the_code():
    demo = json.loads((ROOT / "backend/app/demo.json").read_text(encoding="utf-8"))
    names = {"Apple", "Microsoft", "NVIDIA", "Walmart", "Coca", "Alphabet"}
    names |= {json.loads(line).get("code") or "KO" for line in question_lines()}
    names |= {example["code"] for example in demo["examples"]}
    names |= {name for name in REPORT_TYPES if name != "Report"}
    names |= {path.stem for path in (ROOT / "samples").glob("*.html")}
    groups = {group for person in demo["people"] for group in person["groups"]}
    forbidden = re.compile(
        rf"(?i:{US_ONLY}|\b(?:{'|'.join(map(re.escape, names))})\b)"
        rf"|['\"](?:{'|'.join(map(re.escape, groups))})['\"]"  # as a value: "everyone" is also a word
    )
    found = [
        f"{path.relative_to(ROOT)}:{number}: {match[0]}"
        for path in code_files()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        for match in forbidden.finditer(line)
    ]
    assert found == []


def question_lines():
    for path in (ROOT / "evals").glob("*_draft.jsonl"):
        yield from path.read_text(encoding="utf-8").splitlines()


def code_files():
    backend = [p for p in (ROOT / "backend/app").rglob("*") if p.suffix in (".py", ".sql")]
    folders = ("app", "components", "hooks", "lib", "types")
    page = [
        path
        for folder in folders
        for path in (ROOT / "frontend" / folder).rglob("*.ts*")
        if ".test." not in path.name
    ]
    assert backend and page
    return backend + page
