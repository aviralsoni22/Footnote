import json
from types import SimpleNamespace

import numpy as np
import pytest

from app import search
from app.config import Settings
from app.embeddings import Embedded, embed
from app.llm import KeyRefused
from app.search import SearchIndex, merge_rankings, share_places, words


def chunk(code, subject, text, number=1):
    return {
        "id": f"{code}-2026-1-{number}",
        "code": code,
        "subject": subject,
        "year": 2026,
        "period": "2026",
        "report_type": "10-K",
        "text": text,
    }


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


def test_subject_named_in_the_question_limits_results():
    found = index()
    assert found.codes_named_in("What was Coca-Cola's revenue?") == {"KO"}
    assert found.codes_named_in("KO revenue") == {"KO"}
    assert found.codes_named_in("What was Tesla's revenue?") == set()
    assert found.search("What was Coca-Cola's revenue?") == [CHUNKS[2]]


def test_meaning_search_uses_the_best_piece_of_each_chunk():
    assert index((0.6, 0.8)).search("anything", mode="meaning")[0] == CHUNKS[0]
    assert len(index().search("anything", mode="meaning")) == 3


def test_merging_rewards_agreement():
    assert merge_rankings([[1, 2, 3], [3, 2]])[0] in (2, 3)
    assert merge_rankings([[7, 8], [8, 9]])[0] == 8


def test_balanced_search_keeps_a_passage_only_one_search_found():
    """The answer is 5th by meaning and shares no words with the question."""
    texts = [f"stake report {n}" for n in range(30)] + ["Interest in OpenAI is 25%"]
    chunks = [chunk("ACME", "Acme Inc.", text, n) for n, text in enumerate(texts)]
    closeness = [0.5 - n / 100 for n in range(30)] + [0.455]  # four chunks score higher
    vectors = np.array([[value, 0] for value in closeness], dtype=np.float32)
    # Keyword search ranks chunks 0 to 29 in order too, so merging favours all of them.
    found = SearchIndex(chunks, vectors, np.arange(31), lambda _: np.array([1, 0]))
    answer, question = chunks[30], "How big a stake?"
    assert found.search(question, 10, "meaning").index(answer) == 5
    assert answer not in found.search(question, 10, "keyword")
    assert answer not in found.search(question, 10, "combined")
    assert len(found.search(question)) == 10


def test_places_are_shared_then_filled_from_the_merged_ranking():
    keyword, meaning = [1, 2, 3, 4, 5, 6], [11, 12, 1, 13, 14]
    merged = merge_rankings([keyword, meaning])
    chosen = share_places([keyword, meaning], merged, 6)
    assert {1, 2, 3, 11, 12} < set(chosen)  # 1 is in both, so one place is left over
    assert len(chosen) == len(set(chosen)) == 6
    assert share_places([[], meaning], meaning, 4) == [11, 12, 1, 13]


# ---------- Building and loading the index, with fake embeddings ----------


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A data folder with one parsed report, and an embedder that needs no network."""
    page = {"index": 1, "printed_page": 1, "blocks": []}
    page["blocks"] = [{"type": "text", "text": "Revenue was 5.", "section": "Item 7"}]
    report = {
        "subject": "Acme Inc.",
        "code": "ACME",
        "year": 2026,
        "period": "2026",
        "report_type": "10-K",
        "pages": [page],
    }
    (tmp_path / "parsed").mkdir()
    (tmp_path / "parsed" / "acme.json").write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setattr(search, "DATA", tmp_path)
    monkeypatch.setattr(search, "INDEX", tmp_path / "index")
    monkeypatch.setattr(
        search, "embed", lambda texts, **_: Embedded(np.ones((len(texts), 2)), 1, 0.0)
    )
    settings = Settings(_env_file=None, embedding_model="model-one", search_backend="files")
    monkeypatch.setattr(search, "get_settings", lambda: settings)
    return settings


def test_build_then_load_and_search(project):
    search.build_index()
    [result] = search.load_index().search("What was the revenue?")
    assert result["id"] == "ACME-2026-1-1"


def test_rebuilding_embeds_only_new_text(project, monkeypatch, tmp_path):
    search.build_index()
    asked = []

    def record(texts, **_):
        asked.extend(texts)
        return Embedded(np.ones((len(texts), 2)), 1, 0.0)

    monkeypatch.setattr(search, "embed", record)
    search.build_index()
    assert asked == []
    path = tmp_path / "parsed" / "acme.json"
    other = path.read_text(encoding="utf-8").replace("ACME", "NEW")
    (tmp_path / "parsed" / "new.json").write_text(other, encoding="utf-8")
    search.build_index()
    assert len(asked) == 1
    assert "(NEW)" in asked[0]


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

    def create(model, input, encoding_format, extra_body):
        assert extra_body == {"provider": {"zdr": True, "data_collection": "deny"}}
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


def test_batches_already_paid_for_still_count_when_the_next_one_is_refused():
    def create(model, input, **options):
        if len(input) < 32:
            raise KeyRefused("no")
        items = [SimpleNamespace(index=i, embedding=[1.0]) for i in range(32)]
        return SimpleNamespace(data=items, usage=SimpleNamespace(prompt_tokens=10, cost=0.001))

    client = SimpleNamespace(embeddings=SimpleNamespace(create=create))
    with pytest.raises(KeyRefused) as error:
        embed(["text"] * 40, client=client)
    assert error.value.cost == 0.001
