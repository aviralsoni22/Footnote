"""Measure the vector database against exact in-memory search. Free: no model is called.

Saved passage vectors stand in for question vectors, so this tests search, not answer quality.

  uv run python -m app.benchmark           our real filings, about a minute
  uv run python -m app.benchmark 50000     made-up passages: noisy copies of the real ones
"""

import json
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime

import numpy as np
from qdrant_client import models

from app.config import get_settings
from app.evaluate import EVALS, SEARCH_QUESTIONS, read_questions
from app.search import CANDIDATES, SearchIndex, read_index, words
from app.store import COLLECTION, PUBLIC, Store, chunk_words, connect, create, matches

TEMPORARY = "benchmark_temporary"  # always deleted at the end
NOISE = 0.6  # length of the noise added to a vector of length 1
FAKE_COMPANIES = 100
EXACT = models.SearchParams(exact=True)
RESCORED = models.SearchParams(
    quantization=models.QuantizationSearchParams(rescore=True, oversampling=2.0)
)


def timed(run, items) -> tuple[list, dict]:
    """Results for each item, and how long one took."""
    for item in items[:5]:
        run(item)  # warm up
    results, times = [], []
    for item in items:
        start = time.perf_counter()
        results.append(run(item))
        times.append((time.perf_counter() - start) * 1000)
    p50, p95 = np.percentile(times, [50, 95])
    return results, {"p50_ms": round(float(p50), 1), "p95_ms": round(float(p95), 1)}


def recall(found: list[list], right: list[list], places: int) -> float:
    """The share of the true nearest passages that were found."""
    hits = sum(len(set(f[:places]) & set(r[:places])) for f, r in zip(found, right, strict=True))
    return round(hits / sum(len(r[:places]) for r in right), 4)


def nearest(client, collection, params=None, only=None, limit=CANDIDATES):
    def run(vector):
        found = client.query_points(
            collection,
            query=vector.tolist(),
            using="meaning",
            limit=limit,
            search_params=params,
            query_filter=only,
            with_payload=False,
        )
        return [point.id for point in found.points]

    return run


def wait_until_indexed(client, collection) -> float:
    start, calm = time.time(), 0
    while calm < 3:  # the status can be green for a moment between two jobs
        time.sleep(1)
        info = client.get_collection(collection)
        calm = calm + 1 if info.status == models.CollectionStatus.GREEN else 0
        if time.time() - start > 1500:
            raise TimeoutError("Indexing did not finish in 25 minutes.")
    return round(time.time() - start, 1)


def server_use(collection) -> dict:
    """Memory and disk, read inside the container. `anon` cannot be dropped, `file` is cache."""
    command = f"cat /sys/fs/cgroup/memory.stat; du -sm /qdrant/storage/collections/{collection}"
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "qdrant", "sh", "-c", command],
        cwd=EVALS.parent, capture_output=True, text=True, check=True,
    ).stdout.splitlines()  # fmt: skip
    memory = dict(line.split() for line in out[:-1])
    return {
        "memory_mb": int(memory["anon"]) // 2**20,
        "file_cache_mb": int(memory["file"]) // 2**20,
        "disk_mb": int(out[-1].split()[0]),
    }


def state(client, collection) -> dict:
    info = client.get_collection(collection)
    # Counts both kinds of vector. The keyword ones are always indexed.
    return {
        "points": info.points_count,
        "indexed_vectors_count": info.indexed_vectors_count,
        "segments": info.segments_count,
    }


def real(client, settings) -> dict:
    chunks, vectors, owners = read_index(settings=settings)
    files, database = SearchIndex(chunks, vectors, owners), Store(client, settings)
    rng = np.random.default_rng(1)
    questions = [q["question"] for path in SEARCH_QUESTIONS for q in read_questions(path)]
    stand_ins = vectors[rng.choice(len(vectors), len(questions), replace=False)]
    result = {"collection": state(client, COLLECTION), "questions": len(questions), "modes": {}}
    pairs = list(zip(questions, stand_ins, strict=True))
    for mode in ("keyword", "meaning", "balanced"):

        def ask(index, pair, mode=mode):
            index.embed_question = lambda _: pair[1]
            return [chunk["id"] for chunk in index.search(pair[0], mode=mode)]

        old, old_time = timed(lambda pair: ask(files, pair), pairs)
        new, new_time = timed(lambda pair: ask(database, pair), pairs)
        result["modes"][mode] = {
            "same_places": sum(len(set(a) & set(b)) for a, b in zip(old, new, strict=True)),
            "places": sum(map(len, old)),
            "files": old_time,
            "qdrant": new_time,
        }

    # Nearest passages with no company filter, first as the app runs, then with HNSW forced.
    picks = vectors[rng.choice(len(vectors), 200, replace=False)]
    everyone = models.Filter(must=[matches("owner", [PUBLIC])])
    client.create_collection(
        TEMPORARY,
        vectors_config={
            "meaning": models.VectorParams(size=vectors.shape[1], distance=models.Distance.COSINE)
        },
        hnsw_config=models.HnswConfigDiff(full_scan_threshold=10),
        optimizers_config=models.OptimizersConfigDiff(
            indexing_threshold=10, default_segment_number=1
        ),
    )
    points = [
        models.PointStruct(id=number, vector={"meaning": vector.tolist()})
        for number, vector in enumerate(vectors)
    ]
    client.upload_points(TEMPORARY, points, batch_size=64, wait=True)
    wait_until_indexed(client, TEMPORARY)
    result["nearest"] = {}
    for name, collection, only in (
        ("as the app runs", COLLECTION, everyone),
        ("HNSW forced", TEMPORARY, None),
    ):
        # The first result is the passage itself, so ask for one more and drop it.
        limit = CANDIDATES + 1
        right, exact_time = timed(nearest(client, collection, EXACT, only, limit), picks)
        found, found_time = timed(nearest(client, collection, None, only, limit), picks)
        right, found = [r[1:] for r in right], [f[1:] for f in found]
        result["nearest"][name] = {
            **state(client, collection),
            "recall_10": recall(found, right, 10),
            "recall_50": recall(found, right, 50),
            **found_time,
            "exact": exact_time,
        }
    return result


def same(old, new, field) -> float:
    """The share of places where both searches chose the same thing."""
    hits = 0
    for a, b in zip(old, new, strict=True):
        hits += (Counter(c[field] for c in a) & Counter(c[field] for c in b)).total()
    return round(hits / sum(map(len, old)), 4)


def synthetic(client, settings, count: int) -> dict:
    chunks, vectors, owners = read_index(settings=settings)
    rng = np.random.default_rng(2)
    source = rng.integers(len(vectors), size=count)
    average = float(np.mean([len(words(chunk["text"])) for chunk in chunks]))
    word_vectors = [chunk_words(chunk["text"], average) for chunk in chunks]
    made, made_chunks = np.empty((count, vectors.shape[1]), dtype=np.float32), []
    for start in range(0, count, 1000):
        rows = source[start : start + 1000]
        noise = rng.standard_normal((len(rows), vectors.shape[1]), dtype=np.float32)
        noise *= NOISE / np.linalg.norm(noise, axis=1, keepdims=True)
        block = vectors[rows] + noise
        made[start : start + 1000] = block / np.linalg.norm(block, axis=1, keepdims=True)
    for number, row in enumerate(source):
        company = number % FAKE_COMPANIES
        made_chunks.append(
            chunks[owners[row]]
            | {
                "id": f"FAKE{company}-{number}",
                "ticker": f"FAKE{company}",
                "company": f"Madeup{company} Inc.",
                "owner": PUBLIC if number % 10 else "someone-else",
            }
        )
    result = {"passages": count, "synthetic": True, "noise": NOISE, "ways": {}}
    create(client, settings, vectors.shape[1], chunks, TEMPORARY)
    result["before"] = server_use(TEMPORARY)
    points = (
        models.PointStruct(
            id=number,
            vector={"meaning": made[number].tolist(), "words": word_vectors[owners[row]]},
            payload=made_chunks[number],
        )
        for number, row in enumerate(source)
    )
    start = time.time()
    client.upload_points(TEMPORARY, points, batch_size=64, parallel=4, wait=True)
    result["upload_seconds"] = round(time.time() - start, 1)
    result["then_indexing_seconds"] = wait_until_indexed(client, TEMPORARY)
    print("Loaded and indexed.", result, flush=True)

    asked = rng.choice(len(vectors), 200, replace=False)
    picks = vectors[asked]
    right, exact_time = timed(nearest(client, TEMPORARY, EXACT), picks[:100])

    def measure(name, params=None):
        found, spent = timed(nearest(client, TEMPORARY, params), picks[:100])
        result["ways"][name] = {
            "recall_10": recall(found, right, 10),
            "recall_50": recall(found, right, 50),
            **spent,
            **state(client, TEMPORARY),
            **server_use(TEMPORARY),
        }
        print(name, result["ways"][name], flush=True)

    result["ways"]["exact scan"] = {"recall_10": 1.0, "recall_50": 1.0, **exact_time}
    measure("HNSW")

    # The whole search, as the app runs it, against the same search in memory.
    files = SearchIndex(made_chunks, made, np.arange(count))
    database = Store(client, settings, owners=(PUBLIC, "someone-else"), collection=TEMPORARY)
    base = [q["question"] for path in SEARCH_QUESTIONS for q in read_questions(path)]
    plain = list(zip(base[:40], picks, strict=False))
    named = [(f"FAKE{n}: {q}", v) for n, (q, v) in enumerate(plain)]

    def ask(index, pair):
        index.embed_question = lambda _: pair[1]
        return index.search(pair[0])

    result["whole_search"] = {}
    for name, pairs in (("all companies", plain), ("one company named", named)):
        old, old_time = timed(lambda pair: ask(files, pair), pairs)
        new, new_time = timed(lambda pair: ask(database, pair), pairs)
        result["whole_search"][name] = {
            # Copies of one text tie on keywords, so ids can differ where the text is the same.
            "same_ids": same(old, new, "id"),
            "same_texts": same(old, new, "text"),
            "files": old_time,
            "qdrant": new_time,
        }
    public = Store(client, settings, collection=TEMPORARY)
    seen = [chunk for pair in named[:20] for chunk in found_owners(public, pair)]
    result["private_passages_leaked"] = sum(owner != PUBLIC for owner in seen)
    result["files_memory_mb"] = made.nbytes // 2**20  # the vectors alone
    print(result["whole_search"], flush=True)

    # Small copies in memory (int8), full vectors on disk to re-score the best ones.
    client.update_collection(
        TEMPORARY,
        vectors_config={"meaning": models.VectorParamsDiff(on_disk=True)},
        quantization_config=models.ScalarQuantization(
            scalar=models.ScalarQuantizationConfig(
                type=models.ScalarType.INT8, quantile=0.99, always_ram=True
            )
        ),
    )
    result["int8_rebuild_seconds"] = wait_until_indexed(client, TEMPORARY)
    measure("HNSW with int8, re-scored", RESCORED)
    return result


def found_owners(database, pair) -> list[str]:
    database.embed_question = lambda _: pair[1]
    return [chunk["owner"] for chunk in database.search(pair[0])]


def main() -> int:
    settings = get_settings()
    client = connect(settings)
    client.delete_collection(TEMPORARY)
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    try:
        result = synthetic(client, settings, count) if count else real(client, settings)
    finally:
        client.delete_collection(TEMPORARY)
    result = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "server": "Qdrant 1.21.0",
    } | result
    name = f"{'synthetic' if count else 'real'}-{datetime.now():%Y%m%d-%H%M%S}.json"
    path = EVALS / "results" / "database" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    print("Points in the real collection:", client.count(COLLECTION).count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
