"""The tools the agent may use: search, read a main statement, and calculate.

They only read. Whose filings may be seen is fixed by the search object they are given, so the model
cannot choose it. A tool's reply is text for the model, with filing text marked as quoted data.
"""

from app.ask import quoted
from app.calculator import OPERATIONS, CalculationError, Result, calculate
from app.chunks import STATEMENTS
from app.search import COMPANY_PLACES, Passages

TOOLS = {  # name: (what it does, what it needs)
    "search": (
        "find passages in one company's filing",
        {"company": "name or ticker", "query": "what to look for, in a few words"},
    ),
    "statement": (
        "read a whole main financial statement",
        {"company": "name or ticker", "which": " or ".join(STATEMENTS)},
    ),
    "calculate": (
        "do one calculation. The result gets an id, such as R1, for use in later calculations",
        {"operation": " or ".join(OPERATIONS), "figures": "a list of figures"},
    ),
}


class ToolError(Exception):
    """A request that cannot be run. The message tells the model what to change."""


class Tools:
    """One question's use of the tools. Remembers what was read and worked out."""

    def __init__(self, index: Passages):
        self.index = index
        self.chunks: dict[str, dict] = {}
        self.results: dict[str, Result] = {}

    def run(self, name: str, given: dict) -> str:
        if name not in TOOLS:
            raise ToolError(f"there is no tool called '{name}'. The tools are {', '.join(TOOLS)}")
        needed = TOOLS[name][1]
        if set(given) != set(needed):
            raise ToolError(f"{name} needs exactly these: {', '.join(needed)}")
        return getattr(self, name)(**given)

    def company(self, name: str) -> str:
        name = str(name)
        found = self.index.tickers_named_in(name) or self.index.tickers_named_in(name.upper())
        if len(found) != 1:
            raise ToolError(f"no single company with a loaded filing matches '{name[:60]}'")
        return found.pop()

    def search(self, company: str, query: str) -> str:
        ticker = self.company(company)
        if not isinstance(query, str) or not query.strip():
            raise ToolError("search needs a query in words")
        found = self.index.search(query[:300], COMPANY_PLACES, tickers={ticker})
        return self.show(found) or "Nothing found."

    def statement(self, company: str, which: str) -> str:
        ticker = self.company(company)
        if not isinstance(which, str) or which not in STATEMENTS:
            raise ToolError(f"which must be {' or '.join(STATEMENTS)}")
        found = [c for c in self.index.statements(ticker) if c["statement"] == which]
        newest = max((chunk["fiscal_year"] for chunk in found), default=None)
        found = [chunk for chunk in found if chunk["fiscal_year"] == newest]
        return self.show(found) or f"No {which} was recognised for {ticker}. Use search instead."

    def calculate(self, operation: str, figures: list[dict]) -> str:
        try:
            result = calculate(operation, figures, list(self.chunks.values()), self.results)
        except CalculationError as error:
            return f"Refused: {error}."
        result.id = f"R{len(self.results) + 1}"
        self.results[result.id] = result
        doubts = "".join(f" Warning: {warning}." for warning in result.warnings)
        return f"{result.id}: {result.sentence}{doubts}"

    def show(self, chunks: list[dict]) -> str:
        """Each passage is sent in full only once, to save tokens."""
        lines = []
        for chunk in chunks:
            seen = chunk["id"] in self.chunks
            lines.append(f"{chunk['id']} is shown above." if seen else quoted(chunk))
            self.chunks[chunk["id"]] = chunk
        return "\n".join(lines)
