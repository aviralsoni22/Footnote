"""Measure search and answers on the draft questions.

From the backend folder:
  uv run python -m app.evaluate            search only, a tiny cost to embed the questions
  uv run python -m app.evaluate --answers  also asks the real model, which spends OpenRouter credits
"""

import json
import sys
from functools import cache

from app.ask import answer_question, numbers_in
from app.config import DATA
from app.explainer import write_facts
from app.llm import LLMError
from app.search import MODES, PLACES, load_index
from app.store import StoreError

EVALS = DATA.parent / "evals"
QUESTIONS = EVALS / "questions_draft.jsonl"
SEARCH_QUESTIONS = (  # the last file was written to test "balanced" and is not for tuning
    QUESTIONS,
    EVALS / "search_questions_draft.jsonl",
    EVALS / "fusion_questions_draft.jsonl",
)
SPEND_LIMIT = 0.25  # US dollars for one run


def read_questions(path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def right_page(chunk: dict, question: dict) -> bool:
    return chunk["ticker"] == question["ticker"] and chunk["printed_page"] in question["pages"]


def rank_of_right_page(index, question: dict, mode: str) -> int | None:
    results = index.search(question["question"], PLACES, mode)
    hits = [n for n, chunk in enumerate(results, start=1) if right_page(chunk, question)]
    return hits[0] if hits else None


def grade(question: dict, answer) -> list[str]:
    """Return the problems with an answer. An empty list means it passed."""
    if question["type"] == "unanswerable":
        return [] if answer.refused else ["answered a question the filings do not answer"]
    if answer.refused:
        return ["refused a question the filings do answer"]
    problems = list(answer.warnings)
    expected = {value.replace(",", "") for value in question["expected"]}
    if not expected <= numbers_in(answer.reply.text):
        problems.append(f"expected {', '.join(question['expected'])}")
    if not any(right_page(chunk, question) for chunk in answer.sources):
        problems.append(f"cited none of the right pages {question['pages']}")
    return problems


def compare_search(index, questions: list[dict]) -> None:
    questions = [q for q in questions if q["pages"]]
    print(f"Position of the right page in the {PLACES} chunks the model reads (- means missing)")
    print("question  " + "  ".join(f"{mode:>8}" for mode in MODES))
    first, found = dict.fromkeys(MODES, 0), dict.fromkeys(MODES, 0)
    for question in questions:
        ranks = [rank_of_right_page(index, question, mode) for mode in MODES]
        for mode, rank in zip(MODES, ranks, strict=True):
            first[mode] += rank == 1
            found[mode] += rank is not None
        print(f"{question['id']:>8}  " + "  ".join(f"{rank or '-':>8}" for rank in ranks))
    print("   top 1  " + "  ".join(f"{first[mode]:>5}/{len(questions)}" for mode in MODES))
    print("   found  " + "  ".join(f"{found[mode]:>5}/{len(questions)}" for mode in MODES))


def run_answers(index, questions: list[dict], ask=None) -> float:
    options = {"ask": ask} if ask else {}
    spent, highest, passed = 0.0, 0.0, 0
    for question in questions:
        if spent + 2 * highest > SPEND_LIMIT:
            print(f"Stopped before question {question['id']}: close to ${SPEND_LIMIT}.")
            break
        try:
            answer = answer_question(question["question"], index, **options)
        except LLMError as error:
            print(f"Stopped at question {question['id']}: {error}")
            break
        if answer.reply.cost is None:
            print("Stopped: OpenRouter did not report a cost, so the limit cannot be enforced.")
            break
        spent += answer.reply.cost
        highest = max(highest, answer.reply.cost)
        problems = grade(question, answer)
        passed += not problems
        pages = [f"{c['ticker']} p.{c['printed_page']}" for c in answer.sources]
        print(f"\n{question['id']}. {question['question']}")
        print(f"   expected: {', '.join(question['expected']) or 'a refusal'}")
        print(f"   answer:   {answer.reply.text}")
        print(
            f"   cited:    {', '.join(pages) or 'nothing'}   cost: ${answer.reply.cost:.6f}"
            f"   {answer.reply.seconds:.1f} s"
        )
        print(f"   result:   {'PASS' if not problems else 'FAIL: ' + '; '.join(problems)}")
    print(f"\nModel: {answer.reply.model}" if spent else "")
    print(f"Passed {passed} of {len(questions)}. Spent ${spent:.6f}.")
    return spent


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        index = load_index()
        index.embed_question = cache(index.embed_question)  # pay for each question once
        for path in SEARCH_QUESTIONS:
            print(f"\n{path.name}")
            compare_search(index, read_questions(path))
    except (LLMError, StoreError, FileNotFoundError) as error:
        print(f"Error: {error}")
        return 1
    if "--answers" in sys.argv[1:]:
        run_answers(index, read_questions(QUESTIONS))
    write_facts()
    return 0


if __name__ == "__main__":
    sys.exit(main())
