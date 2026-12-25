"""Compare search models and answer models on the draft questions, within a spending limit.

From the backend folder:  uv run python -m app.compare --limit 0.10
Models are listed in evals/compare_models.json. Results go to evals/results/. Indexes that
already exist in data/compare are reused, so running it again only pays for the answers.
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from functools import partial
from statistics import median
from time import perf_counter

import httpx

from app.ask import answer_question
from app.chunks import count_tokens
from app.config import DATA, get_settings
from app.evaluate import EVALS, grade, read_questions, right_page
from app.explainer import write_facts
from app.llm import LLMError, ask_model
from app.search import build_index, load_chunks, load_index, split_pieces

RESULTS = EVALS / "results"
DEPTH = 50  # how far down the results to look when scoring
PROMPT_TOKENS = 12_000  # a generous guess at one question with its passages


class Budget:
    def __init__(self, limit: float):
        self.limit, self.spent = limit, 0.0

    def allows(self, estimate: float) -> bool:
        return self.spent + estimate <= self.limit


def live_prices() -> dict[str, dict]:
    """Prices and input limits from OpenRouter's public lists. No key is sent.

    Companies that keep nothing can cost more, so with that rule their highest price counts.
    """
    base, found = get_settings().llm_base_url, {}
    for path in ("/models", "/embeddings/models"):
        for model in httpx.get(base + path, timeout=30).raise_for_status().json()["data"]:
            found[model["id"]] = {
                "input": float(model["pricing"]["prompt"]),
                "output": float(model["pricing"]["completion"]),
                "context": model["context_length"],
            }
    if get_settings().private_providers_only:
        private = httpx.get(f"{base}/endpoints/zdr", timeout=30).raise_for_status().json()["data"]
        for route in private:
            for ours, theirs in (("input", "prompt"), ("output", "completion")):
                if price := found.get(route["model_id"]):
                    price[ours] = max(price[ours], float(route["pricing"][theirs]))
    return found


# ---------- Search models ----------


def score_ranks(ranks: list[int | None]) -> dict:
    """MRR, mean reciprocal rank, averages 1/position: 1.0 means always first."""
    return {
        "top_1": sum(rank == 1 for rank in ranks),
        "top_5": sum(rank is not None and rank <= 5 for rank in ranks),
        "mrr": round(sum(1 / rank for rank in ranks if rank) / len(ranks), 3),
    }


def rank_questions(index, questions: list[dict], mode: str) -> dict[int, int | None]:
    ranks = {}
    for question in questions:
        results = index.search(question["question"], DEPTH, mode)
        hits = [n for n, chunk in enumerate(results, start=1) if right_page(chunk, question)]
        ranks[question["id"]] = hits[0] if hits else None
    return ranks


def test_index(index, sets: dict[str, list[dict]], modes: list[str]) -> dict:
    """Score each search mode on each set of questions."""
    embed_question, times, saved = index.embed_question, [], {}

    def timed(question):  # embed each question once, and time it
        if question not in saved:
            started = perf_counter()
            saved[question] = embed_question(question)
            times.append(perf_counter() - started)
        return saved[question]

    index.embed_question = timed
    result = {}
    for mode in modes:
        for name, questions in sets.items():
            ranks = rank_questions(index, questions, mode)
            result.setdefault(mode, {})[name] = score_ranks(list(ranks.values())) | {"ranks": ranks}
    if times:
        result["query_seconds"] = round(median(times), 3)
    return result


def compare_search_models(models, sets, prices, budget) -> tuple[list[dict], dict]:
    chunks = load_chunks()
    results, indexes = [], {}
    for entry in models:
        name, price = entry["model"], prices[entry["model"]]
        settings = get_settings().model_copy(
            update={
                "embedding_model": name,
                "embedding_question_prefix": entry["question_prefix"],
                "embedding_piece_tokens": int(min(8000, price["context"] * 0.9)),
            }
        )
        folder = DATA / "compare" / name.replace("/", "_")
        row = {"model": name, "price_per_million": round(price["input"] * 1e6, 4)}
        row["context"] = price["context"]
        try:
            index = load_index(folder, settings)
            row["reused_index"] = True
        except FileNotFoundError:
            pieces, owners = split_pieces(chunks, settings.embedding_piece_tokens)
            estimate = 1.2 * price["input"] * sum(count_tokens(piece) for piece in pieces)
            row["tables_split"] = sum(owners.count(n) > 1 for n in set(owners))
            if not budget.allows(estimate):
                print(f"{name}: skipped, about ${estimate:.3f} would pass the limit")
                results.append(row | {"skipped": "over the spending limit"})
                continue
            print(f"{name}: about ${estimate:.3f}")
            budget.spent += build_index(folder, settings)["cost"]
            index = load_index(folder, settings)
        row |= json.loads((folder / "details.json").read_text(encoding="utf-8"))
        if not results:
            keyword = test_index(index, sets, ["keyword"])
            results.append({"model": "keyword only", **keyword})
        results.append(row | test_index(index, sets, ["meaning", "combined"]))
        indexes[name] = index
    return results, indexes


# ---------- Answer models ----------


def compare_answer_models(models, index, questions, prices, budget) -> list[dict]:
    results = []
    for name in models:
        price, answers = prices[name], []
        worst = price["input"] * PROMPT_TOKENS + price["output"] * get_settings().llm_reply_tokens
        row = {"model": name, "price_in_out": [price["input"] * 1e6, price["output"] * 1e6]}
        for question in questions:
            if not budget.allows(worst):
                row["stopped"] = f"before question {question['id']}: spending limit"
                break
            try:
                answer = answer_question(
                    question["question"], index, ask=partial(ask_model, model=name)
                )
            except LLMError as error:
                budget.spent += worst  # a failed call may still have been charged
                answers.append({"id": question["id"], "problems": [str(error)], "error": True})
                continue
            reply = answer.reply
            budget.spent += worst if reply.cost is None else reply.cost
            answers.append(
                {
                    "id": question["id"],
                    "type": question["type"],
                    "expected": question["expected"],
                    "expected_pages": question["pages"],
                    "answer": reply.text,
                    "refused": answer.refused,
                    "cited": [f"{c['code']} p.{c['printed_page']}" for c in answer.sources],
                    "warnings": answer.warnings,
                    "problems": grade(question, answer),
                    "model": reply.model,
                    "provider": reply.provider,
                    "tokens": [reply.input_tokens, reply.output_tokens],
                    "cost": reply.cost,
                    "seconds": round(reply.seconds, 2),
                }
            )
        results.append(row | summarise(answers) | {"answers": answers})
        print(f"{name}: {results[-1]['passed']}/{len(answers)}, ${budget.spent:.4f} spent so far")
    return results


def summarise(answers: list[dict]) -> dict:
    done = [a for a in answers if not a.get("error")]
    answerable = [a for a in done if a["type"] != "unanswerable"]
    costs = [a["cost"] for a in done if a["cost"] is not None]
    return {
        "asked": len(answers),
        "passed": sum(not a["problems"] for a in answers),
        "right_value": sum(
            not a["refused"] and not any(p.startswith("expected ") for p in a["problems"])
            for a in answerable
        ),
        "right_page": sum(
            not a["refused"] and not any(p.startswith("cited none") for p in a["problems"])
            for a in answerable
        ),
        "right_refusals": sum(a["refused"] for a in done if a["type"] == "unanswerable"),
        "warnings": sum(len(a["warnings"]) for a in done),
        "errors": len(answers) - len(done),
        "total_cost": round(sum(costs), 6),
        "median_seconds": round(median(a["seconds"] for a in done), 1) if done else None,
        "providers": sorted({a["provider"] or "unknown" for a in done}),
    }


# ---------- Report ----------


def to_markdown(report: dict) -> str:
    sizes = report["question_counts"]
    lines = [f"# Model comparison, {report['date'][:10]}", "", "## Search", ""]
    heads = [f"{name} ({size}): top 1 / top 5 / MRR" for name, size in sizes.items()]
    lines += [
        "| Model | Mode | " + " | ".join(heads) + " | $ per 1M tokens | Index cost | Query time |",
        "|---" * (len(heads) + 5) + "|",
    ]
    for row in report["search"]:
        for mode in ("keyword", "meaning", "combined"):
            if mode not in row:
                continue
            scores = [f"{s['top_1']} / {s['top_5']} / {s['mrr']}" for s in row[mode].values()]
            paid = (
                f"{row['price_per_million']} | ${row['cost']:.4f} | {row['query_seconds']} s"
                if "cost" in row
                else "free | free | -"
            )
            lines.append(f"| {row['model']} | {mode} | {' | '.join(scores)} | {paid} |")
        if "skipped" in row:
            lines.append(f"| {row['model']} | skipped: {row['skipped']} |")
    lines += [
        "",
        f"## Answers (search fixed: {report['answer_search_model']}, balanced)",
        "",
        (
            "| Model | Passed | Right value | Right page | Right refusals | Warnings | Errors "
            "| Cost per question | Median time |"
        ),
        "|---" * 9 + "|",
    ]
    for row in report["answers"]:
        each = row["total_cost"] / max(1, row["asked"] - row["errors"])
        lines.append(
            f"| {row['model']} | {row['passed']}/{row['asked']} | {row['right_value']} "
            f"| {row['right_page']} | {row['right_refusals']} | {row['warnings']} "
            f"| {row['errors']} | ${each:.5f} | {row['median_seconds']} s |"
        )
    return "\n".join([*lines, "", f"Spent in this run: ${report['spent']:.4f}", ""])


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare search and answer models.")
    parser.add_argument("--limit", type=float, required=True, help="most US dollars to spend")
    budget = Budget(parser.parse_args().limit)
    sys.stdout.reconfigure(encoding="utf-8")

    models = json.loads((EVALS / "compare_models.json").read_text(encoding="utf-8"))
    names = ("questions_draft.jsonl", "search_questions_draft.jsonl")
    first, harder = (read_questions(EVALS / name) for name in names)
    sets = {"first": [q for q in first if q["pages"]], "harder": harder}
    try:
        prices = live_prices()
        search, indexes = compare_search_models(models["search"], sets, prices, budget)
        if not indexes:
            raise LLMError("No search model fitted the spending limit.")
        best = max(
            (row for row in search if row["model"] in indexes),
            key=lambda row: sum(s["mrr"] * len(s["ranks"]) for s in row["combined"].values()),
        )["model"]
        answers = compare_answer_models(models["answers"], indexes[best], first, prices, budget)
    except (LLMError, httpx.HTTPError) as error:
        print(f"Error: {error}")
        return 1

    now = datetime.now(UTC)
    report = {
        "date": now.isoformat(timespec="seconds"),
        "question_files_sha256": {
            name: hashlib.sha256((EVALS / name).read_bytes()).hexdigest() for name in names
        },
        "question_counts": {name: len(questions) for name, questions in sets.items()},
        "search": search,
        "answer_search_model": best,
        "answers": answers,
        "spent": round(budget.spent, 6),
    }
    RESULTS.mkdir(exist_ok=True)
    stem = f"comparison-{now:%Y%m%d-%H%M%S}"
    (RESULTS / f"{stem}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    markdown = to_markdown(report)
    (RESULTS / f"{stem}.md").write_text(markdown, encoding="utf-8")
    print("\n" + markdown)
    write_facts()
    return 0


if __name__ == "__main__":
    sys.exit(main())
