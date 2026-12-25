"""The database code, against Qdrant's in-memory mode. No server, network or key is needed."""

import warnings

import numpy as np
import pytest
from qdrant_client import QdrantClient

from app import load as loader
from app import store
from app.config import Settings
from app.search import SearchIndex
from app.store import COLLECTION, Store, StoreError, connect, create, load_filing

SETTINGS = Settings(_env_file=None)


def chunk(ticker, company, number, text, year=2026):
    return {
        "id": f"{ticker}-{year}-1-{number}",
        "ticker": ticker,
        "company": company,
        "fiscal_year": year,
        "section": "Item 7",
        "kind": "text",
        "text": text,
    }


ACME = [
    chunk("ACME", "Acme Inc.", 1, "Revenue was 331,839 million"),
    chunk("ACME", "Acme Inc.", 2, "Employees work in many countries"),
]
COLA = [chunk("KO", "COCA COLA CO", 1, "Revenue came from drinks")]
VECTORS = np.eye(3, dtype=np.float32)


@pytest.fixture
def client():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # in-memory mode warns that it ignores field indexes
        client = QdrantClient(":memory:")
        create(client, SETTINGS, 3, ACME + COLA)
        load_filing(client, SETTINGS, ACME, VECTORS[:2], [0, 1])
        load_filing(client, SETTINGS, COLA, VECTORS[2:], [0])
        yield client


def open_store(client, vector=(1, 0, 0), **options):
    found = Store(client, SETTINGS, **options)
    found.embed_question = lambda question: np.array(vector, dtype=np.float32)
    return found


def ids(results):
    return [result["id"] for result in results]


def test_finds_by_word_and_by_meaning(client):
    found = open_store(client, (0, 1, 0))
    assert ids(found.search("331,839", mode="keyword")) == ["ACME-2026-1-1"]
    assert ids(found.search("staff", mode="meaning"))[0] == "ACME-2026-1-2"
    assert len(found.search("revenue")) == 3


def test_company_in_the_question_limits_results(client):
    found = open_store(client)
    assert ids(found.search("What was Coca-Cola's revenue?")) == ["KO-2026-1-1"]
    assert ids(found.search("KO revenue")) == ["KO-2026-1-1"]


def test_named_companies_bring_their_own_passages_and_statements(client):
    old = chunk("KO", "COCA COLA CO", 1, "Old balance sheet", 2025) | {"statement": "balance sheet"}
    new = chunk("KO", "COCA COLA CO", 2, "Balance sheet") | {"statement": "balance sheet"}
    load_filing(client, SETTINGS, [old], VECTORS[:1], [0])
    load_filing(client, SETTINGS, COLA + [new], VECTORS[1:], [0, 1])
    in_memory = SearchIndex(
        ACME + COLA + [old, new], np.eye(5)[:, :3], range(5), lambda _: VECTORS[0]
    )
    for found in (open_store(client), in_memory):
        both = ids(found.passages("Compare Acme and Coca-Cola employees"))
        assert {"ACME-2026-1-1", "ACME-2026-1-2", "KO-2026-1-1", "KO-2026-1-2"} <= set(both)
        assert len(both) == len(set(both))
        assert [c["id"] for c in found.statements("ACME")] == []
        assert (found.years("KO"), found.years("ACME")) == ([2025, 2026], [2026])
        assert ids(found.passages("employees")) == ids(found.search("employees"))
    secret = [new | {"id": "KO-2026-9-9", "page_index": 9}]
    load_filing(client, SETTINGS, secret, VECTORS[:1], [0], owner="user-1")
    assert "KO-2026-9-9" not in ids(open_store(client).passages("Coca-Cola assets"))


def test_private_chunks_are_seen_only_by_their_owner(client):
    secret = [chunk("ACME", "Secret Startup", 1, "Revenue was 777 million")]
    load_filing(client, SETTINGS, secret, VECTORS[:1], [0], owner="user-1")
    for mode in ("keyword", "meaning", "combined", "balanced"):
        for question in ("Revenue 777", "Secret Startup revenue", "ACME revenue"):
            results = open_store(client).search(question, mode=mode)
            assert all(result["owner"] == "public" for result in results)
    assert "Secret Startup" not in open_store(client).values("company")
    mine = open_store(client, owners=("public", "user-1")).search("777", mode="keyword")
    assert [result["text"] for result in mine] == ["Revenue was 777 million"]
    # The same chunk id, from another owner, must not replace the public one.
    assert ids(open_store(client).search("331,839", mode="keyword")) == ["ACME-2026-1-1"]
    with pytest.raises(ValueError, match="whose chunks"):
        open_store(client, owners=())


def test_reloading_updates_and_removes_but_never_duplicates(client):
    load_filing(client, SETTINGS, ACME, VECTORS[:2], [0, 1])
    assert client.count(COLLECTION).count == 3
    changed = [ACME[0] | {"text": "Revenue was 5"}]
    load_filing(client, SETTINGS, changed, VECTORS[:1], [0])
    assert client.count(COLLECTION).count == 2  # the second chunk is gone, Coca-Cola is not
    found = open_store(client)
    assert found.search("331,839", mode="keyword") == []
    assert found.search("ACME revenue", mode="keyword")[0]["text"] == "Revenue was 5"


def test_a_long_table_in_pieces_is_returned_once(client):
    load_filing(client, SETTINGS, COLA, VECTORS[1:], [0, 0])
    assert client.count(COLLECTION).count == 4
    assert ids(open_store(client, (0, 1, 1)).search("KO drinks")) == ["KO-2026-1-1"]


def test_another_embedding_model_is_refused(client):
    other = Settings(_env_file=None, embedding_model="other/model")
    with pytest.raises(StoreError, match="other embedding settings"):
        Store(client, other)
    with pytest.raises(StoreError, match="other embedding settings"):
        load_filing(client, other, ACME, VECTORS[:2], [0, 1])


def test_keyword_scores_match_the_in_memory_search(client):
    everything = ACME + COLA
    scores = SearchIndex(everything).keywords.scores("revenue drinks 331,839")
    points = client.query_points(
        COLLECTION, query=store.question_words("revenue drinks 331,839"), using="words"
    ).points
    ours = {c["id"]: s for c, s in zip(everything, scores, strict=True) if s > 0}
    assert {p.payload["id"]: p.score for p in points} == pytest.approx(ours, rel=1e-4)


@pytest.mark.filterwarnings("ignore")
def test_loader_fills_and_updates_one_company(monkeypatch):
    saved = ([*ACME, *COLA], VECTORS, np.array([0, 1, 2]))
    monkeypatch.setattr(loader, "read_index", lambda settings: saved)
    client = QdrantClient(":memory:")
    assert loader.load(client, SETTINGS) == 3
    assert loader.load(client, SETTINGS, {"KO"}) == 3
    assert ids(open_store(client, (0, 0, 1)).search("x", mode="meaning"))[0] == "KO-2026-1-1"
    with pytest.raises(StoreError, match="TSLA"):
        loader.load(client, SETTINGS, {"TSLA"})
    assert loader.load(client, SETTINGS, fresh=True) == 3


def test_empty_or_stopped_database_says_what_to_run():
    with pytest.raises(StoreError, match="app.load"):
        Store(QdrantClient(":memory:"), SETTINGS)
    with pytest.raises(StoreError, match="docker compose up -d"):
        connect(Settings(_env_file=None, qdrant_url="http://127.0.0.1:1"))


def test_real_server():
    """Skipped unless the database is running and filled."""
    try:
        found = Store(connect(SETTINGS), SETTINGS)
    except StoreError as error:
        pytest.skip(str(error))
    results = found.search("What was NVIDIA's finished goods inventory?", mode="keyword")
    assert results
    assert {result["ticker"] for result in results} == {"NVDA"}
