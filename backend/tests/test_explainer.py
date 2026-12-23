import json
import re

import pytest

from app import explainer, search
from app.chunks import split_text

STALE = "docs/data.js is out of date. From backend, run: uv run python -m app.explainer"


def saved_facts():
    text = explainer.OUTPUT.read_text(encoding="utf-8")
    return json.loads(text.split(explainer.START, 1)[1].rstrip().removesuffix(";"))


def same(facts):
    """Compare as JSON, the way the file stores them."""
    saved, fresh = saved_facts(), json.loads(json.dumps(facts))
    for name in fresh:
        assert saved.get(name) == fresh[name], f"{STALE} ({name} changed)"


def test_page_matches_the_code_saved_results_and_journey():
    same(explainer.facts_from_git())


def test_page_matches_the_index():
    if not (search.INDEX / "vectors.npy").exists():
        pytest.skip("no index on this computer")
    same(explainer.facts_from_data())


def test_every_value_the_page_shows_exists():
    """A renamed field would otherwise show as "not measured" on the page."""
    page = (explainer.OUTPUT.parent / "index.html").read_text(encoding="utf-8")
    paths = set(re.findall(r'data-v="([^"]+)"', page))
    assert paths
    for path in paths:
        value = saved_facts()
        for key in path.split("."):
            value = len(value) if key == "length" else value.get(key)
            assert value is not None, f"docs/index.html shows {path}, which docs/data.js lacks"


def test_database_results_the_page_reads():
    tests = saved_facts()["evals"]["database_tests"]
    assert 50 < tests["real"]["nearest"]["HNSW forced"]["recall_10"] <= 100  # a percentage
    assert tests["synthetic"]["passages"] >= 50_000
    searches = [tests["real"]["modes"]["balanced"], *tests["synthetic"]["whole_search"].values()]
    assert len(searches) == 3
    for row in searches:
        assert row["files"]["p50_ms"] > 0
        assert row["qdrant"]["p50_ms"] > 0


def test_page_holds_no_key_or_local_path():
    text = explainer.OUTPUT.read_text(encoding="utf-8")
    assert not re.search(r"sk-or-|api_key|[A-Z]:\\|/Users/|/home/", text, re.IGNORECASE)


def test_chunks_do_not_overlap_as_the_page_says():
    text = " ".join(f"word{n}" for n in range(500))
    parts = split_text(text, 50)
    assert len(parts) > 1
    assert " ".join(parts) == text
    assert explainer.chunking()["overlap_tokens"] == 0
