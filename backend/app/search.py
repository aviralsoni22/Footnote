"""Find the chunks that best match a question, by exact words and by meaning.

Build the index once, from the backend folder:  uv run python -m app.search
Building embeds new or changed chunks, which uses a little OpenRouter credit. Then copy the index to
the database, which is free:  uv run python -m app.load
"""

import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from app.chunks import embedding_pieces, make_chunks
from app.config import DATA, Settings, get_settings
from app.embeddings import embed
from app.llm import LLMError

INDEX = DATA / "index"
# "combined" merges both rankings equally. "balanced" also gives each search half the places.
MODES = ("keyword", "meaning", "combined", "balanced")
COMPANY_PLACES = 6  # for each company, when a question names several
PLACES = 10  # how many chunks the model reads
CANDIDATES = 50  # how many results each method contributes before merging
MERGE_K = 60  # higher makes first place count for less
BM25_K1 = 1.5  # how much repeating a word still adds
BM25_B = 0.75  # how strongly long chunks are marked down
COMPANY_SUFFIX = re.compile(r"\b(inc|corp|corporation|co|company|ltd|plc)\b\.?", re.IGNORECASE)
COMMON_WORDS = """
a an and are as at be by did do does for from had has have how in is it its many much of on or
s that the their this to was were what when which who will with
"""


IGNORED = set(COMMON_WORDS.split())


def words(text: str) -> list[str]:
    """Lower-case search words. "331,839" stays one word, and plurals lose their "s"."""
    found = re.findall(r"\d[\d,]*(?:\.\d+)?|[a-z]+", text.lower())
    found = [w.replace(",", "") for w in found if w not in IGNORED]
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in found]


class KeywordSearch:
    """BM25: a chunk scores higher for words that are rare overall and frequent in it."""

    def __init__(self, texts: list[str], k1: float = BM25_K1, b: float = BM25_B):
        self.postings = defaultdict(list)  # word -> [(chunk number, times it appears)]
        lengths = []
        for number, text in enumerate(texts):
            counts = Counter(words(text))
            lengths.append(sum(counts.values()))
            for word, count in counts.items():
                self.postings[word].append((number, count))
        average = sum(lengths) / len(lengths)
        self.k1 = k1
        self.length_penalty = [k1 * (1 - b + b * length / average) for length in lengths]

    def scores(self, question: str) -> np.ndarray:
        total = len(self.length_penalty)
        scores = np.zeros(total)
        for word in set(words(question)):
            matches = self.postings.get(word, [])
            rarity = math.log(1 + (total - len(matches) + 0.5) / (len(matches) + 0.5))
            for number, count in matches:
                scores[number] += (
                    rarity * count * (self.k1 + 1) / (count + self.length_penalty[number])
                )
        return scores


def merge_rankings(rankings: list[list[int]], k: int = MERGE_K) -> list[int]:
    """Reciprocal rank fusion: each list gives a chunk 1 / (k + its position)."""
    scores = defaultdict(float)
    for ranking in rankings:
        for position, number in enumerate(ranking, start=1):
            scores[number] += 1 / (k + position)
    return sorted(scores, key=lambda number: -scores[number])


def choose(rankings: list[list], mode: str, limit: int) -> list:
    merged = merge_rankings(rankings)
    if mode == "balanced":
        merged = share_places(rankings, merged, limit)
    return merged[:limit]


def share_places(rankings: list[list[int]], merged: list[int], limit: int) -> list[int]:
    """Give each ranking an equal share of the places, then fill any left from `merged`.

    Places are left over when both searches pick the same chunk or one finds too few.
    """
    share = limit // len(rankings)
    sure = {number for ranking in rankings for number in ranking[:share]}
    extra = [number for number in merged if number not in sure][: limit - len(sure)]
    return [number for number in merged if number in sure or number in extra]


class Passages:
    """What the model gets to read. Shared by the database and the in-memory search."""

    def passages(self, question: str) -> list[dict]:
        """The best chunks, plus the main financial statements of each company named.

        A statement is one long table, so search ranks it low even when one of its rows is the
        answer. Each company is searched on its own, so one cannot crowd out another.
        """
        named = sorted(self.tickers_named_in(question))
        if not named:
            return self.search(question)
        places = PLACES if len(named) == 1 else COMPANY_PLACES
        found = []
        for ticker in named:
            found += self.search(question, places, tickers={ticker})
            statements = self.statements(ticker)
            newest = max((chunk["fiscal_year"] for chunk in statements), default=None)
            found += [chunk for chunk in statements if chunk["fiscal_year"] == newest]
        return list({(chunk.get("owner"), chunk["id"]): chunk for chunk in found}.values())


class SearchIndex(Passages):
    """Search in memory, comparing every vector. The database in store.py replaces this at scale.

    `vectors` has one row per embedded piece; `owners` says which chunk each row belongs to.
    """

    def __init__(self, chunks, vectors=None, owners=None, embed_question=None):
        self.chunks = chunks
        self.vectors = vectors
        self.owners = owners
        self.embed_question = embed_question
        self.keywords = KeywordSearch([chunk["text"] for chunk in chunks])

    def tickers_named_in(self, question: str) -> set[str]:
        plain = " ".join(re.findall(r"[a-z0-9]+", question.lower()))
        named = set()
        for ticker, company in {(c["ticker"], c["company"]) for c in self.chunks}:
            name = " ".join(re.findall(r"[a-z0-9]+", COMPANY_SUFFIX.sub("", company).lower()))
            if re.search(rf"\b{name}\b", plain) or re.search(rf"\b{ticker}\b", question):
                named.add(ticker)
        return named

    def years(self, ticker: str) -> list[int]:
        """The fiscal years of the filings held for a company."""
        return sorted({c["fiscal_year"] for c in self.chunks if c["ticker"] == ticker})

    def statements(self, ticker: str) -> list[dict]:
        return [c for c in self.chunks if c["ticker"] == ticker and c.get("statement")]

    def search(
        self,
        question: str,
        limit: int = PLACES,
        mode: str = "balanced",
        tickers: set[str] | None = None,
    ) -> list[dict]:
        named = tickers or self.tickers_named_in(question)
        allowed = np.array([not named or chunk["ticker"] in named for chunk in self.chunks])
        rankings = []
        if mode != "meaning":
            rankings.append(self.best(self.keywords.scores(question), allowed, above=0))
        if mode != "keyword":
            scores = np.full(len(self.chunks), -1.0)
            # A chunk is as good as its best piece.
            np.maximum.at(scores, self.owners, self.vectors @ self.embed_question(question))
            rankings.append(self.best(scores, allowed, above=-1))
        return [self.chunks[number] for number in choose(rankings, mode, limit)]

    @staticmethod
    def best(scores, allowed, above) -> list[int]:
        order = np.argsort(-scores, kind="stable")
        return [int(n) for n in order if allowed[n] and scores[n] > above][:CANDIDATES]


def index_details(settings: Settings) -> dict:
    """Saved with the index. Vectors from different models cannot be compared."""
    return {
        "embedding_model": settings.embedding_model,
        "embedding_piece_tokens": settings.embedding_piece_tokens,
    }


def load_index(folder: Path | None = None, settings: Settings | None = None):
    """The search the app uses. Naming a folder always gives the in-memory search of its files."""
    settings = settings or get_settings()
    if not folder and settings.search_backend == "qdrant":
        from app.store import Store, connect  # store.py builds on this file

        return Store(connect(settings), settings)
    chunks, vectors, owners = read_index(folder, settings)
    return SearchIndex(
        chunks,
        vectors,
        owners,
        lambda question: embed([question], question=True, settings=settings).vectors[0],
    )


def read_index(folder: Path | None = None, settings: Settings | None = None):
    """The saved chunks, vectors, and the chunk number each vector belongs to."""
    folder, settings = folder or INDEX, settings or get_settings()
    details = folder / "details.json"
    if not details.exists():
        raise FileNotFoundError("No search index yet. Run: uv run python -m app.search")
    saved = json.loads(details.read_text(encoding="utf-8"))
    if any(saved.get(name) != value for name, value in index_details(settings).items()):
        raise FileNotFoundError(
            "The embedding settings changed. Rebuild the index: uv run python -m app.search"
        )
    return (
        json.loads((folder / "chunks.json").read_text(encoding="utf-8")),
        np.load(folder / "vectors.npy"),
        np.load(folder / "owners.npy"),
    )


def load_chunks() -> list[dict]:
    """Make chunks from every parsed filing."""
    paths = sorted((DATA / "parsed").glob("*.json"))
    return [
        chunk
        for path in paths
        for chunk in make_chunks(json.loads(path.read_text(encoding="utf-8")))
    ]


def split_pieces(chunks: list[dict], limit: int) -> tuple[list[str], list[int]]:
    """Return the texts to embed, and the chunk number each belongs to."""
    pieces, owners = [], []
    for number, chunk in enumerate(chunks):
        for piece in embedding_pieces(chunk, limit):
            pieces.append(piece)
            owners.append(number)
    return pieces, owners


def build_index(folder: Path | None = None, settings: Settings | None = None) -> dict:
    """Embed new or changed chunks, save the index and return its details, including the cost.

    Vectors already saved for the same text are reused, so adding a filing costs only that filing.
    """
    folder, settings = folder or INDEX, settings or get_settings()
    chunks = load_chunks()
    if not chunks:
        raise FileNotFoundError("No parsed filings. Run: uv run python -m app.filings <folder>")
    pieces, owners = split_pieces(chunks, settings.embedding_piece_tokens)
    known = {}
    try:
        old_chunks, old_vectors, _ = read_index(folder, settings)
        old_pieces, _ = split_pieces(old_chunks, settings.embedding_piece_tokens)
        known = dict(zip(old_pieces, old_vectors, strict=True))
    except FileNotFoundError:
        pass  # no index yet, or one made with other settings
    new = [piece for piece in dict.fromkeys(pieces) if piece not in known]
    print(f"Embedding {len(new)} new pieces of {len(pieces)}. This can take a few minutes.")
    tokens, cost = 0, 0.0
    if new:
        embedded = embed(new, settings=settings)
        tokens, cost = embedded.tokens, embedded.cost
        known |= dict(zip(new, embedded.vectors, strict=True))
    vectors = np.array([known[piece] for piece in pieces], dtype=np.float32)
    print(f"Used {tokens} tokens, costing ${cost:.6f}")
    details = index_details(settings) | {
        "chunks": len(chunks),
        "pieces": len(pieces),
        "vector_size": vectors.shape[1],
        "tokens": tokens,
        "cost": cost,
    }
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "details.json").unlink(missing_ok=True)  # an interrupted save must not look complete
    (folder / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    np.save(folder / "owners.npy", np.array(owners))
    np.save(folder / "vectors.npy", vectors)
    (folder / "details.json").write_text(json.dumps(details), encoding="utf-8")
    print(f"Saved the index to {folder}")
    return details


if __name__ == "__main__":
    try:
        build_index()
        print("Now copy it to the database: uv run python -m app.load")
    except (LLMError, FileNotFoundError) as error:
        sys.exit(f"Error: {error}")
