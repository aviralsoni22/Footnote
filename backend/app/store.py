"""The vector database (Qdrant): keyword and meaning search over any number of filings.

Start it from the project folder:  docker compose up -d
Fill it from the backend folder:   uv run python -m app.load
"""

import re
import zlib
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from uuid import NAMESPACE_URL, uuid5

import numpy as np
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from app.chunks import STATEMENTS
from app.config import Settings
from app.embeddings import embed
from app.search import (
    BM25_B,
    BM25_K1,
    CANDIDATES,
    COMPANY_SUFFIX,
    PLACES,
    Passages,
    choose,
    index_details,
    words,
)

COLLECTION = "chunks"
PUBLIC = "public"  # owner of the company filings. A private upload will carry its user instead.
UPLOAD_BATCH = 64
FILTERED_FIELDS = ("ticker", "company", "section", "kind", "statement")


class StoreError(Exception):
    """The database cannot be used. The message says what to do and is safe to show."""


def connect(settings: Settings) -> QdrantClient:
    client = QdrantClient(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key.get_secret_value() or None,
        timeout=30,
        check_compatibility=False,  # the first real call reports problems more clearly
    )
    try:
        client.get_collections()
    except ResponseHandlingException as error:
        raise StoreError(
            "The vector database is not running. Start Docker Desktop, then run this in the "
            "project folder: docker compose up -d"
        ) from error
    except UnexpectedResponse as error:
        raise StoreError(
            f"The vector database refused the request ({error.status_code})."
        ) from error
    return client


@contextmanager
def clear_errors() -> Iterator[None]:
    try:
        yield
    except (ResponseHandlingException, UnexpectedResponse) as error:
        raise StoreError("The vector database stopped answering. Is it running?") from error


def matches(field: str, values: Iterable[str]) -> models.FieldCondition:
    return models.FieldCondition(key=field, match=models.MatchAny(any=sorted(values)))


# ---------- Keyword weights ----------


def word_number(word: str) -> int:
    """Qdrant stores words as numbers, and the same word must always get the same one."""
    return zlib.crc32(word.encode())


def chunk_words(text: str, average_length: float) -> models.SparseVector:
    """The part of BM25 that depends on this chunk. Qdrant adds how rare each word is."""
    found = Counter(word_number(word) for word in words(text))
    penalty = BM25_K1 * (1 - BM25_B + BM25_B * sum(found.values()) / average_length)
    weights = [count * (BM25_K1 + 1) / (count + penalty) for count in found.values()]
    return models.SparseVector(indices=list(found), values=weights)


def question_words(question: str) -> models.SparseVector:
    numbers = sorted({word_number(word) for word in words(question)})
    return models.SparseVector(indices=numbers, values=[1.0] * len(numbers))


# ---------- Filling the database ----------


def create(
    client, settings: Settings, vector_size: int, chunks: list[dict], collection=COLLECTION
) -> None:
    client.create_collection(
        collection,
        vectors_config={
            "meaning": models.VectorParams(size=vector_size, distance=models.Distance.COSINE)
        },
        sparse_vectors_config={"words": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        # The average is fixed here, so chunks added later are scored on the same scale.
        metadata=index_details(settings)
        | {"average_length": float(np.mean([len(words(chunk["text"])) for chunk in chunks]))},
    )
    keyword = models.PayloadSchemaType.KEYWORD
    for field in FILTERED_FIELDS:
        client.create_payload_index(collection, field, keyword)
    client.create_payload_index(collection, "fiscal_year", models.PayloadSchemaType.INTEGER)
    client.create_payload_index(
        collection,
        "owner",
        models.KeywordIndexParams(type=models.KeywordIndexType.KEYWORD, is_tenant=True),
    )


def check(client: QdrantClient, settings: Settings, collection: str = COLLECTION) -> dict:
    """Return what the collection was made with, or say why it cannot be used."""
    if not client.collection_exists(collection):
        raise StoreError("The vector database is empty. Run: uv run python -m app.load")
    saved = client.get_collection(collection).config.metadata or {}
    if any(saved.get(name) != value for name, value in index_details(settings).items()):
        raise StoreError(
            "The vector database was filled with other embedding settings. "
            "Rebuild it: uv run python -m app.load --fresh"
        )
    return saved


def load_filing(client, settings, chunks: list[dict], vectors, owners, owner: str = PUBLIC) -> None:
    """Add one filing, or replace it if it is already there. Other filings are not touched.

    `vectors` and `owners` are as in SearchIndex, for this filing's chunks.
    """
    average = check(client, settings)["average_length"]
    points, pieces = [], Counter()
    for vector, number in zip(vectors, owners, strict=True):
        chunk = chunks[number]
        piece = pieces[number]
        pieces[number] += 1
        vector = {"meaning": vector.tolist()}
        if piece == 0:  # the words of a long table are searched once, as a whole
            vector["words"] = chunk_words(chunk["text"], average)
        name = f"{owner}/{chunk['id']}/{piece}"  # same name, same point: a reload never duplicates
        points.append(
            models.PointStruct(
                id=str(uuid5(NAMESPACE_URL, name)), vector=vector, payload=chunk | {"owner": owner}
            )
        )
    client.upload_points(COLLECTION, points, batch_size=UPLOAD_BATCH, wait=True)
    leftovers = models.Filter(
        must=[
            matches("owner", [owner]),
            matches("ticker", [chunks[0]["ticker"]]),
            models.FieldCondition(
                key="fiscal_year", match=models.MatchValue(value=chunks[0]["fiscal_year"])
            ),
        ],
        must_not=[models.HasIdCondition(has_id=[point.id for point in points])],
    )
    client.delete(COLLECTION, models.FilterSelector(filter=leftovers), wait=True)


# ---------- Searching ----------


class Store(Passages):
    """Same `search` as SearchIndex, answered by the database.

    `owners` is whose chunks may be seen. Every query is limited to them.
    """

    def __init__(self, client, settings: Settings, owners=(PUBLIC,), collection=COLLECTION):
        check(client, settings, collection)
        if not owners:
            raise ValueError("A search must say whose chunks it may see.")
        self.client = client
        self.collection = collection
        self.visible = matches("owner", owners)
        # A question may be searched once for each company it names, but is paid for once.
        self.embed_question = lru_cache(maxsize=16)(
            lambda question: embed([question], question=True, settings=settings).vectors[0]
        )

    def values(self, field: str, **where: Iterable[str]) -> list:
        only = [self.visible, *(matches(name, values) for name, values in where.items())]
        # ponytail: lists every company per question. Keep a company table past about 10,000.
        hits = self.client.facet(
            self.collection, key=field, facet_filter=models.Filter(must=only), limit=10_000
        ).hits
        return [hit.value for hit in hits]

    def tickers_named_in(self, question: str) -> set[str]:
        """Companies the question names, by ticker or name, among those this user may see."""
        plain = " ".join(re.findall(r"[a-z0-9]+", question.lower()))
        with clear_errors():
            tickers = self.values("ticker")
            named = {t for t in tickers if re.search(rf"\b{re.escape(t)}\b", question)}
            companies = []
            for company in self.values("company"):
                name = " ".join(re.findall(r"[a-z0-9]+", COMPANY_SUFFIX.sub("", company).lower()))
                if name and re.search(rf"\b{name}\b", plain):
                    companies.append(company)
            return named | set(self.values("ticker", company=companies)) if companies else named

    def years(self, ticker: str) -> list[int]:
        """The fiscal years of the filings held for a company."""
        with clear_errors():
            return sorted(int(year) for year in self.values("fiscal_year", ticker=[ticker]))

    def statements(self, ticker: str) -> list[dict]:
        only = [self.visible, matches("ticker", [ticker]), matches("statement", STATEMENTS)]
        with clear_errors():
            points, _ = self.client.scroll(
                self.collection, scroll_filter=models.Filter(must=only), limit=100
            )
        return [point.payload for point in points]

    def search(
        self,
        question: str,
        limit: int = PLACES,
        mode: str = "balanced",
        tickers: set[str] | None = None,
    ) -> list[dict]:
        tickers = tickers or self.tickers_named_in(question)
        # Only what this user may see and, if companies are named, only theirs.
        allowed = models.Filter(
            must=[self.visible, *([matches("ticker", tickers)] if tickers else [])]
        )
        queries = []
        if mode != "meaning":
            queries.append(("words", question_words(question)))
        if mode != "keyword":
            queries.append(("meaning", self.embed_question(question).tolist()))
        with clear_errors():
            answers = self.client.query_batch_points(
                self.collection,
                [
                    models.QueryRequest(
                        query=query,
                        using=using,
                        filter=allowed,
                        limit=CANDIDATES,
                        with_payload=True,
                    )
                    for using, query in queries
                ],
            )
        found, rankings = {}, []
        for answer in answers:
            # Keyed by owner too: two people may upload the same filing. A long table can appear
            # once per piece, and its best place counts.
            keys = [(p.payload["owner"], p.payload["id"]) for p in answer.points]
            found |= dict(zip(keys, (p.payload for p in answer.points), strict=True))
            rankings.append(list(dict.fromkeys(keys)))
        return [found[key] for key in choose(rankings, mode, limit)]
