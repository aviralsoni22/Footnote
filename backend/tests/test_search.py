import json
from types import SimpleNamespace

import numpy as np
import pytest

from app import search
from app.config import Settings
from app.embeddings import Embedded, embed
from app.search import SearchIndex, merge_rankings, words


def chunk(ticker, company, text, number=1):
    return {"id": f"{ticker}-2026-1-{number}", "ticker": ticker, "company": company, "text": text}


CHUNKS = [
    chunk("ACME", "Acme Inc.", "Revenue was 331,839 million"),
    chunk("ACME", "Acme Inc.", "Employees work in many countries", 2),
    chunk("KO", "COCA COLA CO", "Revenue came from drinks"),
]
VECTORS = np.array([[1, 0], [0, 1], [0.6, 0.8], [0, 0.9]], dtype=np.float32)
OWNERS = np.array([0, 1, 0, 2])  # chunk 0 has two pieces


def index(vector=(1, 0)):
    return SearchIndex(CHUNKS, VECTORS, OWNERS, lambda question: np.array(vector))


def test_words_keep_numbers_whole_and_drop_plurals():
    assert words("The sales of 331,839 units at $4.93 across business") == [
        "sale", "331839", "unit", "4.93", "across", "business",
    ]  # fmt: skip


def test_keyword_search_finds_a_number():
    assert index().search("331,839", mode="keyword") == [CHUNKS[0]]


def test_company_named_in_the_question_limits_results():
    found = index()
    assert found.tickers_named_in("What was Coca-Cola's revenue?") == {"KO"}
    assert found.tickers_named_in("KO revenue") == {"KO"}
    assert found.tickers_named_in("What was Tesla's revenue?") == set()
    assert found.search("What was Coca-Cola's revenue?") == [CHUNKS[2]]


def test_meaning_search_uses_the_best_piece_of_each_chunk():
    assert index((0.6, 0.8)).search("anything", mode="meaning")[0] == CHUNKS[0]
    assert len(index().search("anything", mode="meaning")) == 3


def test_merging_rewards_agreement():
    assert merge_rankings([[1, 2, 3], [3, 2]])[0] in (2, 3)
    assert merge_rankings([[7, 8], [8, 9]])[0] == 8


# ---------- Building and loading the index, with fake embeddings ----------


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A data folder with one parsed filing, and an embedder that needs no network."""
    page = {"index": 1, "printed_page": 1, "blocks": []}
    page["blocks"] = [{"type": "text", "text": "Revenue was 5.", "section": "Item 7"}]
    filing = {"company": "Acme Inc.", "ticker": "ACME", "fiscal_year": 2026, "pages": [page]}
    (tmp_path / "parsed").mkdir()
    (tmp_path / "parsed" / "acme.json").write_text(json.dumps(filing), encoding="utf-8")
    monkeypatch.setattr(search, "DATA", tmp_path)
    monkeypatch.setattr(search, "INDEX", tmp_path / "index")
    monkeypatch.setattr(
        search, "embed", lambda texts, **_: Embedded(np.ones((len(texts), 2)), 1, 0.0)
    )
    settings = Settings(_env_file=None, embedding_model="model-one")
    monkeypatch.setattr(search, "get_settings", lambda: settings)
    return settings


def test_build_then_load_and_search(project):
    search.build_index()
    [result] = search.load_index().search("What was the revenue?")
    assert result["id"] == "ACME-2026-1-1"


def test_changing_the_embedding_model_forces_a_rebuild(project):
    search.build_index()
    project.embedding_model = "model-two"
    with pytest.raises(FileNotFoundError, match="Rebuild the index"):
        search.load_index()


def test_missing_index_says_what_to_run(project):
    with pytest.raises(FileNotFoundError, match="No search index yet"):
        search.load_index()


def test_embeddings_are_batched_ordered_and_costed():
    calls = []

    def create(model, input, encoding_format):
        calls.append(input)
        items = [SimpleNamespace(index=i, embedding=[3.0, 4.0 * i]) for i in range(len(input))]
        usage = SimpleNamespace(prompt_tokens=10, cost=0.001)
        return SimpleNamespace(data=items[::-1], usage=usage)  # out of order on purpose

    client = SimpleNamespace(embeddings=SimpleNamespace(create=create))
    result = embed([str(n) for n in range(70)], client=client)
    assert [len(call) for call in calls] == [32, 32, 6]
    assert np.allclose(result.vectors[:2], [[1, 0], [0.6, 0.8]])
    assert (result.tokens, round(result.cost, 6)) == (30, 0.003)
    embed(["Revenue?"], question=True, client=client)
    assert calls[-1][0].startswith("Instruct:")
    assert calls[-1][0].endswith("Query: Revenue?")
