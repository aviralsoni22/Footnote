"""The tools the agent may use: search, read a main statement, and calculate.

They only read. Whose reports may be seen is fixed by the search object they are given, so the model
cannot choose it. A tool's reply is text for the model, with report text marked as quoted data.
"""

from app.ask import quoted
from app.calculator import OPERATIONS, CalculationError, Result, calculate
from app.rules import STATEMENTS
from app.search import SUBJECT_PLACES, Passages

TOOLS = {  # name: (what it does, what it needs)
    "search": (
        "find passages in the reports on one subject, such as a company or a department",
        {"subject": "its name or code, as listed", "query": "what to look for, in a few words"},
    ),
    "statement": (
        "read a whole main financial statement, if the report has them",
        {"subject": "its name or code", "which": " or ".join(STATEMENTS)},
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

    def __init__(self, index: Passages, question: str = ""):
        self.question = question  # the years it names decide which reports are read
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

    def subject(self, name: str) -> str:
        name = str(name)
        found = self.index.codes_named_in(name) or self.index.codes_named_in(name.upper())
        if len(found) != 1:
            raise ToolError(f"no single subject of a loaded report matches '{name[:60]}'")
        return found.pop()

    def search(self, subject: str, query: str) -> str:
        code = self.subject(subject)
        if not isinstance(query, str) or not query.strip():
            raise ToolError("search needs a query in words")
        years = self.index.years_to_use(code, self.question)
        found = self.index.search(query[:300], SUBJECT_PLACES, codes={code}, years=years or None)
        return self.show(found) or "Nothing found."

    def statement(self, subject: str, which: str) -> str:
        code = self.subject(subject)
        if not isinstance(which, str) or which not in STATEMENTS:
            raise ToolError(f"which must be {' or '.join(STATEMENTS)}")
        years = self.index.years_to_use(code, self.question)
        found = [c for c in self.index.statements_for(code, years) if c["statement"] == which]
        return self.show(found) or f"No {which} was recognised for {code}. Use search instead."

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
