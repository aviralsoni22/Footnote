"""Check that the newer question sets match the filings they were written from."""

import json
import re

import pytest

from app import search
from app.evaluate import HELDOUT, LARGER, STEPS, read_questions

QUESTIONS = [q for path in (LARGER, HELDOUT, STEPS) for q in read_questions(path)]


def test_questions_are_complete():
    assert len({question["id"] for question in QUESTIONS}) == len(QUESTIONS) == 86
    for question in QUESTIONS:
        answerable = question["type"] != "unanswerable"
        assert bool(question["expected"]) == bool(question["pages"]) == answerable
        assert bool(question["evidence"]) == answerable


def test_evidence_is_in_the_filings():
    path = search.INDEX / "chunks.json"
    if not path.exists():
        pytest.skip("no index on this computer")
    chunks = json.loads(path.read_text(encoding="utf-8"))
    for question in QUESTIONS:
        for evidence in question["evidence"]:
            ticker, page, quote = re.fullmatch(r"(\w+) p\.(\d+): (.+)", evidence).groups()
            pages = question["pages"]
            assert int(page) in (pages[ticker] if isinstance(pages, dict) else pages)
            assert any(
                quote in chunk["text"]
                for chunk in chunks
                if (chunk["ticker"], chunk["printed_page"]) == (ticker, int(page))
            ), question["id"]
