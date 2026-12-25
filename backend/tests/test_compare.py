from types import SimpleNamespace

from app import compare
from app.compare import Budget, compare_answer_models, score_ranks, summarise, test_index
from app.llm import LLMError, Reply

test_index.__test__ = False  # an app function, not a test
CHUNK = {
    "id": "ACME-2026-1-1",
    "code": "ACME",
    "printed_page": 3,
    "report_type": "10-K",
    "text": "Revenue was 5",
}
QUESTION = {"id": 1, "type": "lookup", "code": "ACME", "question": "Q", "expected": ["5"]}
QUESTION["pages"] = [3]
PRICES = {"fake/model": {"input": 0.0, "output": 0.05 / 4000, "context": 1000}}  # worst case $0.05
INDEX = SimpleNamespace(passages=lambda _: [CHUNK])


def test_scores():
    assert score_ranks([1, 2, 6, None]) == {"top_1": 1, "top_5": 2, "mrr": 0.417}


def test_each_question_is_embedded_once():
    calls = []

    class Fake:
        def embed_question(self, question):
            calls.append(question)

        def search(self, question, limit, mode):
            self.embed_question(question)
            return [CHUNK]

    result = test_index(Fake(), {"first": [QUESTION]}, ["meaning", "combined"])
    assert calls == ["Q"]
    assert result["combined"]["first"]["top_1"] == 1


def test_answer_comparison_stops_at_the_limit(monkeypatch):
    def ask(instructions, message, model):
        return Reply("It was 5 [ACME-2026-1-1].", model, "host", 10, 5, 0.04, 1.0)

    monkeypatch.setattr(compare, "ask_model", ask)
    budget = Budget(0.10)
    [row] = compare_answer_models(["fake/model"], INDEX, [QUESTION] * 5, PRICES, budget)
    assert row["asked"] == row["passed"] == 2
    assert budget.spent <= 0.10
    assert "spending limit" in row["stopped"]


def test_failed_calls_count_against_the_limit_and_are_reported(monkeypatch):
    def ask(instructions, message, model):
        raise LLMError("down")

    monkeypatch.setattr(compare, "ask_model", ask)
    budget = Budget(0.12)
    [row] = compare_answer_models(["fake/model"], INDEX, [QUESTION] * 5, PRICES, budget)
    assert (row["asked"], row["errors"], row["passed"]) == (2, 2, 0)


def test_summary_counts_refusals_separately():
    base = {"cost": 0.1, "seconds": 1, "provider": "x", "warnings": []}
    answers = [
        base | {"type": "lookup", "refused": True, "problems": ["refused a question"]},
        base | {"type": "unanswerable", "refused": True, "problems": []},
    ]
    result = summarise(answers)
    assert (result["passed"], result["right_value"], result["right_refusals"]) == (1, 0, 1)
