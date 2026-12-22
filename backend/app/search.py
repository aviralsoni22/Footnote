"""Find the chunks that best match a question, by exact words and by meaning.

Build the index once, from the backend folder:  uv run python -m app.search
Building embeds every chunk, which uses a little OpenRouter credit.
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
MODES = ("keyword", "meaning", "combined")
CANDIDATES = 50  # how many results each method contributes before merging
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

    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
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


def merge_rankings(rankings: list[list[int]], k: int = 60) -> list[int]:
    """Reciprocal rank fusion: each list gives a chunk 1 / (k + its position)."""
    scores = defaultdict(float)
    for ranking in rankings:
        for position, number in enumerate(ranking, start=1):
            scores[number] += 1 / (k + position)
    return sorted(scores, key=lambda number: -scores[number])


class SearchIndex:
    """`vectors` has one row per embedded piece; `owners` says which chunk each row belongs to."""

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

    def search(self, question: str, limit: int = 8, mode: str = "combined") -> list[dict]:
        named = self.tickers_named_in(question)
        allowed = np.array([not named or chunk["ticker"] in named for chunk in self.chunks])
        rankings = []
        if mode in ("keyword", "combined"):
            rankings.append(self.best(self.keywords.scores(question), allowed, above=0))
        if mode in ("meaning", "combined"):
            scores = np.full(len(self.chunks), -1.0)
            # A chunk is as good as its best piece.
            np.maximum.at(scores, self.owners, self.vectors @ self.embed_question(question))
            rankings.append(self.best(scores, allowed, above=-1))
        return [self.chunks[number] for number in merge_rankings(rankings)[:limit]]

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


def load_index(folder: Path | None = None, settings: Settings | None = None) -> SearchIndex:
    folder, settings = folder or INDEX, settings or get_settings()
    details = folder / "details.json"
    if not details.exists():
        raise FileNotFoundError("No search index yet. Run: uv run python -m app.search")
    saved = json.loads(details.read_text(encoding="utf-8"))
    if any(saved.get(name) != value for name, value in index_details(settings).items()):
        raise FileNotFoundError(
            "The embedding settings changed. Rebuild the index: uv run python -m app.search"
        )
    return SearchIndex(
        json.loads((folder / "chunks.json").read_text(encoding="utf-8")),
        np.load(folder / "vectors.npy"),
        np.load(folder / "owners.npy"),
        lambda question: embed([question], question=True, settings=settings).vectors[0],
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
    """Embed every chunk, save the index and return its details, including the cost."""
    folder, settings = folder or INDEX, settings or get_settings()
    chunks = load_chunks()
    if not chunks:
        raise FileNotFoundError("No parsed filings. Run: uv run python -m app.filings <folder>")
    pieces, owners = split_pieces(chunks, settings.embedding_piece_tokens)
    print(f"Embedding {len(pieces)} pieces from {len(chunks)} chunks. This can take a few minutes.")
    embedded = embed(pieces, settings=settings)
    print(f"Used {embedded.tokens} tokens, costing ${embedded.cost:.6f}")
    details = index_details(settings) | {
        "chunks": len(chunks),
        "pieces": len(pieces),
        "vector_size": embedded.vectors.shape[1],
        "tokens": embedded.tokens,
        "cost": embedded.cost,
    }
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "details.json").unlink(missing_ok=True)  # an interrupted save must not look complete
    (folder / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    np.save(folder / "owners.npy", np.array(owners))
    np.save(folder / "vectors.npy", embedded.vectors)
    (folder / "details.json").write_text(json.dumps(details), encoding="utf-8")
    print(f"Saved the index to {folder}")
    return details


if __name__ == "__main__":
    try:
        build_index()
    except (LLMError, FileNotFoundError) as error:
        sys.exit(f"Error: {error}")
