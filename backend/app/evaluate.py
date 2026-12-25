"""Measure search and answers on the draft questions.

From the backend folder:
  uv run python -m app.evaluate            search only, a tiny cost to embed the questions
  uv run python -m app.evaluate --answers  also asks the real model, which spends OpenRouter credits
  uv run python -m app.evaluate --larger   only asks the 50 larger-set questions, and saves the answers
  uv run python -m app.evaluate --larger calculation comparison   only these types of question
"""

import json
import sys
from datetime import datetime
from functools import cache, partial

from app.agent import TRACES, run_agent
from app.ask import answer_question
from app.config import DATA, get_settings
from app.database import StoreError, open_reports
from app.explainer import write_facts
from app.llm import LLMError
from app.numbers import NUMBER
from app.search import MODES, PLACES, QuestionError

EVALS = DATA.parent / "evals"
QUESTIONS = EVALS / "questions_draft.jsonl"
SEARCH_QUESTIONS = (  # the last file was written to test "balanced" and is not for tuning
    QUESTIONS,
    EVALS / "search_questions_draft.jsonl",
    EVALS / "fusion_questions_draft.jsonl",
)
LARGER = EVALS / "larger_questions_draft.jsonl"  # already used to choose fixes
STEPS = EVALS / "steps_questions_draft.jsonl"  # for the agent
HELDOUT = EVALS / "heldout_questions_draft.jsonl"  # not for tuning
SPEND_LIMIT = 0.05  # US dollars for one run


def read_questions(path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def right_page(chunk: dict, question: dict) -> bool:
    pages = question["pages"]
    if isinstance(pages, dict):  # a comparison lists pages for each subject
        return chunk["printed_page"] in pages.get(chunk["code"], [])
    return chunk["code"] == question["code"] and chunk["printed_page"] in pages


def rank_of_right_page(index, question: dict, mode: str) -> int | None:
    results = index.search(question["question"], PLACES, mode)
    hits = [n for n, chunk in enumerate(results, start=1) if right_page(chunk, question)]
    return hits[0] if hits else None


def grade(question: dict, answer) -> list[str]:
    """Return the problems with an answer. An empty list means it passed."""
    if question["type"] == "unanswerable":
        return [] if answer.refused else ["answered a question the reports do not answer"]
    if answer.refused:
        return ["refused a question the reports do answer"]
    problems = list(answer.warnings)
    expected = {value.replace(",", "") for value in question["expected"]}
    also_right = {value.replace(",", "") for value in question.get("accept", [])}
    shown = {match.replace(",", "") for match in NUMBER.findall(answer.reply.text)}
    if not (expected <= shown or also_right & shown):
        problems.append(f"expected {', '.join(question['expected'])}")
    if question.get("says", "") not in answer.reply.text.lower():
        problems.append(f"expected it to say '{question['says']}'")
    right = {chunk["code"] for chunk in answer.sources if right_page(chunk, question)}
    needed = set(question["pages"]) if isinstance(question["pages"], dict) else {question["code"]}
    if not needed <= right:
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


def run_answers(
    index, questions: list[dict], ask=None, save_to=None, answerer=answer_question
) -> float:
    options = {"ask": ask} if ask else {}
    spent, highest, passed, saved = 0.0, 0.0, 0, []
    for question in questions:
        if spent + 2 * highest > SPEND_LIMIT:
            print(f"Stopped before question {question['id']}: close to ${SPEND_LIMIT}.")
            break
        try:
            answer = answerer(question["question"], index, **options)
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
        saved.append(
            {
                "id": question["id"],
                "type": question["type"],
                "question": question["question"],
                "expected": question["expected"],
                "answer": answer.reply.text,
                "model_text": answer.model_text,
                "refused": answer.refused,
                "worked_out": [result.formula for result in answer.calculations],
                "notes": [note for result in answer.calculations for note in result.notes],
                "cited": [chunk["id"] for chunk in answer.sources],
                "steps": getattr(answer, "steps", []),
                "problems": problems,
                "model": answer.reply.model,
                "provider": answer.reply.provider,
                "private_providers_only": get_settings().private_providers_only,
                "tokens": [answer.reply.input_tokens, answer.reply.output_tokens],
                "cost": answer.reply.cost,
                "seconds": round(answer.reply.seconds, 2),
            }
        )
        pages = [f"{c['code']} p.{c['printed_page']}" for c in answer.sources]
        print(f"\n{question['id']}. {question['question']}")
        print(f"   expected: {', '.join(question['expected']) or 'a refusal'}")
        print(f"   answer:   {answer.reply.text}")
        print(
            f"   cited:    {', '.join(pages) or 'nothing'}   cost: ${answer.reply.cost:.6f}"
            f"   {answer.reply.seconds:.1f} s"
        )
        print(f"   result:   {'PASS' if not problems else 'FAIL: ' + '; '.join(problems)}")
    if save_to and saved:
        save_to.parent.mkdir(parents=True, exist_ok=True)
        report = {"date": datetime.now().isoformat(timespec="seconds"), "spent": round(spent, 6)}
        report |= {"asked": len(saved), "passed": passed, "answers": saved}
        save_to.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nSaved to {save_to}")
    print(f"\nModel: {answer.reply.model}" if spent else "")
    print(f"Passed {passed} of {len(questions)}. Spent ${spent:.6f}.")
    return spent


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        index = open_reports()
        index.embed_question = cache(index.embed_question)  # pay for each question once
        for name, path in {"larger": LARGER, "heldout": HELDOUT, "steps": STEPS}.items():
            if f"--{name}" in sys.argv[1:]:
                types = set(sys.argv[1:]) - {f"--{name}"}
                chosen = [q for q in read_questions(path) if not types or q["type"] in types]
                file = f"{name}-{datetime.now():%Y%m%d-%H%M%S}.json"
                answerer = (
                    partial(run_agent, save_to=TRACES) if name == "steps" else answer_question
                )
                save_to = EVALS / "results" / "answers" / file
                run_answers(index, chosen, save_to=save_to, answerer=answerer)
                return 0
        for path in SEARCH_QUESTIONS:
            print(f"\n{path.name}")
            compare_search(index, read_questions(path))
    except (LLMError, StoreError, QuestionError, FileNotFoundError) as error:
        print(f"Error: {error}")
        return 1
    if "--answers" in sys.argv[1:]:
        run_answers(index, read_questions(QUESTIONS))
    write_facts()
    return 0


if __name__ == "__main__":
    sys.exit(main())
