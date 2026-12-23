"""Fill the vector database from the saved index. Free: nothing is embedded again.

From the backend folder:
  uv run python -m app.load           add or update every filing
  uv run python -m app.load NVDA      only this company's filings
  uv run python -m app.load --fresh   delete everything in the database first
"""

import sys

import numpy as np

from app.config import get_settings
from app.search import read_index
from app.store import COLLECTION, StoreError, check, connect, create, load_filing


def load(client, settings, tickers: set[str] = frozenset(), fresh: bool = False) -> int:
    chunks, vectors, owners = read_index(settings=settings)
    unknown = tickers - {chunk["ticker"] for chunk in chunks}
    if unknown:
        raise StoreError(f"Not in the saved index: {', '.join(sorted(unknown))}")
    if fresh and client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    if not client.collection_exists(COLLECTION):
        create(client, settings, vectors.shape[1], chunks)
    check(client, settings)
    filings = dict.fromkeys((chunk["ticker"], chunk["fiscal_year"]) for chunk in chunks)
    for ticker, year in filings:
        if tickers and ticker not in tickers:
            continue
        numbers = [
            n for n, c in enumerate(chunks) if (c["ticker"], c["fiscal_year"]) == (ticker, year)
        ]
        rows = np.isin(owners, numbers)
        own_numbers = np.searchsorted(numbers, owners[rows])  # counted within this filing
        own_chunks = [chunks[n] for n in numbers]
        load_filing(client, settings, own_chunks, vectors[rows], own_numbers)
        print(f"{ticker} {year}: {len(numbers)} chunks")
    return client.count(COLLECTION).count


def main() -> int:
    names = set(sys.argv[1:])
    settings = get_settings()
    try:
        total = load(connect(settings), settings, names - {"--fresh"}, "--fresh" in names)
    except (StoreError, FileNotFoundError) as error:
        print(f"Error: {error}")
        return 1
    print(f"The database holds {total} vectors.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
