"""Find the chunks that best match a question, by exact words and by meaning.

Build the index once, from the backend folder:  uv run python -m app.search
Building embeds new or changed chunks, which uses a little OpenRouter credit. Then copy the index to
the database, which is free:  uv run python -m app.load
"""

import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from app.chunks import embedding_pieces, make_chunks
from app.config import DATA, Settings, get_settings
from app.embeddings import embed
from app.llm import LLMError
from app.numbers import decimal_mark
from app.rules import NAME_ENDING, RULES

INDEX = DATA / "index"
# "combined" merges both rankings equally. "balanced" also gives each search half the places.
MODES = ("keyword", "meaning", "combined", "balanced")
SUBJECT_PLACES = 6  # for each one, when a question names several subjects
PLACES = 10  # how many chunks the model reads
CANDIDATES = 50  # how many results each method contributes before merging
YEAR = re.compile(r"\b(?:19|20)\d\d\b")
MERGE_K = 60  # higher makes first place count for less
BM25_K1 = 1.5  # how much repeating a word still adds
BM25_B = 0.75  # how strongly long chunks are marked down
IGNORED = set(RULES["common_words"].split())


def fold(text: str) -> str:
    """Lower case without accents, so "Société" is found by typing "societe"."""
    letters = unicodedata.normalize("NFD", text.lower())
    return "".join(letter for letter in letters if not unicodedata.combining(letter))


def words(text: str) -> list[str]:
    """Search words. "331,839" stays one word, and plurals lose their "s"."""
    found = re.findall(r"\d[\d,]*(?:\.\d+)?|[^\W\d_]+", fold(text))
    found = [w.replace(",", "") for w in found if w not in IGNORED]
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in found]


def plain_words(text: str) -> str:
    """Folded, with one space between words and nothing else. Names are compared like this."""
    return " ".join(re.findall(r"[^\W_]+", fold(text)))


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


class QuestionError(Exception):
    """The question cannot be answered as asked. The message says why and is safe to show."""


class Passages:
    """What the model gets to read. Shared by the database and the in-memory search."""

    # A report's subject is what it is about: a company, a department or a topic. Its code is short
    # for it, such as the letters a company trades under, and is the same for all reports on that subject.
    other_names: tuple[tuple[str, str], ...] = ()  # (code, what else people call the subject)
    max_subjects = Settings.model_fields["max_subjects"].default

    def codes_named_in(self, question: str) -> set[str]:
        """The codes of the subjects a question names, by code or name, among the reports in use."""
        plain = plain_words(question)
        named = {c for c, name in self.other_names if re.search(rf"\b{name}\b", plain)}
        for code, subject, _ in self.loaded():
            name = plain_words(NAME_ENDING.sub("", subject))
            by_name = name and re.search(rf"\b{name}\b", plain)
            if by_name or re.search(rf"\b{re.escape(code)}\b", question):
                named.add(code)
        return named

    def years(self, code: str) -> list[int]:
        """The years of the reports in use for a subject. A report may have none."""
        return sorted({year for c, _, year in self.loaded() if c == code and year})

    def years_to_use(self, code: str, question: str) -> set[int]:
        """Which years' reports a question needs, among those in use for a subject.

        For each year it names, that year's report, or else the next one, which prints earlier
        years beside its own. Empty if it names none, or only later ones.
        """
        years = self.years(code)
        later = [[y for y in years if y >= int(named)] for named in YEAR.findall(question)]
        return {found[0] for found in later if found}

    def describe(self, code: str) -> str:
        """Which reports are in use for a subject, such as "Budget 2025, Budget 2026"."""
        kinds = {(r["period"], r["report_type"]) for r in self.about() if r["code"] == code}
        return ", ".join(f"{kind} {period}".strip() for period, kind in sorted(kinds))

    def subjects_to_compare(self, question: str) -> list[str]:
        """The subjects a question names. Each one adds text for the model to read, so there is
        a limit, checked before anything is spent."""
        named = sorted(self.codes_named_in(question))
        if len(named) > self.max_subjects:
            raise QuestionError(
                f"The question compares {len(named)} names. "
                f"One question can compare up to {self.max_subjects}."
            )
        return named

    def passages(self, question: str) -> list[dict]:
        """The best chunks, plus the main statements of each subject named, or of the only one.

        A statement is one long table, so search ranks it low even when one of its rows is the
        answer. Each subject is searched on its own, so one cannot crowd out another.
        """
        subjects = {code for code, _, _ in self.loaded()}
        # With reports on one subject, "the group's sales" can only mean that one.
        named = self.subjects_to_compare(question) or (list(subjects) if len(subjects) == 1 else [])
        if not named:
            return self.search(question)
        places = PLACES if len(named) == 1 else SUBJECT_PLACES
        found = []
        for code in named:
            years = self.years_to_use(code, question)
            found += self.search(question, places, codes={code}, years=years or None)
            found += self.statements_for(code, years)
        return list({(chunk.get("report_id"), chunk["id"]): chunk for chunk in found}.values())

    def statements_for(self, code: str, years: set[int]) -> list[dict]:
        """A subject's main statements for these years, or for the newest year if there are none."""
        statements = self.statements(code)
        years = years or {max((chunk["year"] or 0 for chunk in statements), default=0)}
        return [chunk for chunk in statements if (chunk["year"] or 0) in years]


class SearchIndex(Passages):
    """Search in memory, comparing every vector. For tests and for comparing models: the app uses
    database.py, which also knows who may see what.

    `vectors` has one row per embedded piece; `owners` says which chunk each row belongs to.
    """

    def __init__(self, chunks, vectors=None, owners=None, embed_question=None):
        self.chunks = chunks
        self.vectors = vectors
        self.owners = owners
        self.embed_question = embed_question
        self.keywords = KeywordSearch([chunk["text"] for chunk in chunks])
        reports = defaultdict(list)
        for chunk in chunks:
            reports[chunk["code"], chunk.get("period")].append(chunk)
        for report in reports.values():
            mark = decimal_mark(chunk["text"] for chunk in report)
            for chunk in report:
                chunk.setdefault("decimal_mark", mark)

    def loaded(self) -> set[tuple[str, str, int]]:
        return {(c["code"], c["subject"], c["year"]) for c in self.chunks}

    def about(self) -> list[dict]:
        return self.chunks

    def statements(self, code: str) -> list[dict]:
        return [c for c in self.chunks if c["code"] == code and c.get("statement")]

    def search(
        self,
        question: str,
        limit: int = PLACES,
        mode: str = "balanced",
        codes: set[str] | None = None,
        years: set[int] | None = None,
    ) -> list[dict]:
        if codes is None:
            codes = self.codes_named_in(question) or None
        allowed = np.array(
            [
                (codes is None or c["code"] in codes) and (years is None or c["year"] in years)
                for c in self.chunks
            ]
        )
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
        # Rounded, so that equal scores stay equal whatever order their parts were added in.
        order = np.argsort(-np.round(scores, 9), kind="stable")
        return [int(n) for n in order if allowed[n] and scores[n] > above][:CANDIDATES]


def index_details(settings: Settings) -> dict:
    """Saved with the index. Vectors from different models cannot be compared."""
    return {
        "embedding_model": settings.embedding_model,
        "embedding_piece_tokens": settings.embedding_piece_tokens,
    }


def load_index(folder: Path | None = None, settings: Settings | None = None) -> SearchIndex:
    """The in-memory search of a saved index."""
    settings = settings or get_settings()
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
    """Make chunks from every parsed report."""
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

    Vectors already saved for the same text are reused, so adding a report costs only that report.
    """
    folder, settings = folder or INDEX, settings or get_settings()
    chunks = load_chunks()
    if not chunks:
        raise FileNotFoundError("No parsed reports. Run: uv run python -m app.reports <folder>")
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
