"""Write docs/data.js: the facts shown on the explainer page, read from the project itself.

From the backend folder:  uv run python -m app.explainer
Free: it calls no model. Numbers come from the code's settings, the reports, the index and
evals/results. Anything that cannot be read is null. Settings are the defaults in config.py, so
backend/.env is never opened.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from app import ask, chunks, database, search
from app.config import DATA, Settings
from app.load import DEMO
from app.migrate import MIGRATIONS
from app.rules import STATEMENTS
from app.tools import TOOLS

ROOT = DATA.parent
RESULTS = ROOT / "evals" / "results"
OUTPUT = ROOT / "docs" / "data.js"
START = "window.FOOTNOTE = "
BUCKET = 100  # tokens in one bar of the size chart
SNIPPET = 200  # characters
EXAMPLES = (108, 9, 12)  # question ids: found by meaning, found in a table, not in the reports


def default(setting: str):
    return Settings.model_fields[setting].default


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def read_results() -> list[tuple[str, dict]]:
    """Every saved result as (file name, contents), newest first."""
    found = [(path.name, read_json(path)) for path in sorted(RESULTS.glob("*.json"))]
    return sorted(found, key=lambda item: item[1]["date"], reverse=True)


def read_question_sets() -> dict[str, list[dict]]:
    return {
        path.name: [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for path in sorted((ROOT / "evals").glob("*questions_draft.jsonl"))
    }


# ---------- Facts from files in Git: code settings and saved results ----------


def chunking() -> dict:
    return {
        "method": "By structure: whole paragraphs are packed together, and each table is kept whole.",
        "text_limit_tokens": chunks.TEXT_LIMIT,
        "overlap_tokens": 0,  # tests/test_explainer.py checks this
        "token_count": "Our own estimate, set slightly high: about 1 token per word plus 1 for "
        "every 8 letters, 1 per 2 digits and 1 per symbol.",
        "long_paragraphs": "Split between sentences, or between words if one sentence is too long.",
        "boundaries": "A chunk never crosses a page or a section of the report, so it has one place to cite. A Word or text file without pages is cited by its heading or its lines.",
        "added_to_front": ["subject", "short code", "period", "section, if the report has them"],
        "tables": f"Never cut. Up to {chunks.NEARBY_BLOCKS} pieces of text just before the table "
        f"({chunks.NEARBY_CHARACTERS} characters each) and its units note are kept with it.",
        "tables_without_headings": "Take the headings of the table directly above, if both have "
        "the same number of columns and no text sits between them.",
    }


def indexing() -> dict:
    example = "Net sales of 331,839 million"
    schema = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(MIGRATIONS.glob("*.sql"))
    )
    compose = ROOT / "docker-compose.yml"
    server = compose.exists() and re.search(r"image: (\S+)", compose.read_text(encoding="utf-8"))
    return {
        "keyword": {
            "method": "BM25",
            "code": "Our own words and weights, in backend/app/search.py and database.py.",
            "k1": search.BM25_K1,
            "b": search.BM25_B,
            "words": "Lower case. Common words are dropped, a plural loses its s, and a number "
            "such as 331,839 stays whole.",
            "words_example": {"text": example, "words": search.words(example)},
        },
        "meaning": {
            "model": default("embedding_model"),
            "piece_limit_tokens": default("embedding_piece_tokens"),
            "question_prefix": default("embedding_question_prefix"),
            "similarity": "Cosine, as a dot product of vectors of length 1.",
            "numbers_kept": database.VECTOR_SIZE,
            "search": "Exact. Every passage of the reports being searched is compared, so none is "
            "missed.",
            "tables_over_limit": "Embedded in groups of rows that all point to the whole table.",
        },
        "storage": "Postgres, with the pgvector add-on. Plain files keep a saved copy that fills it.",
        "database": {
            "name": "Postgres",
            "server": server[1] if server else None,
            "tables": re.findall(r"^create table (\w+)", schema, re.MULTILINE),
            "order": "Find what the person may see, keep only the reports they chose, then search.",
            "access": "Postgres is the one place that enforces access (row-level security). Each passage "
            "carries a group, and every query returns only passages whose report and own group both "
            "include the person.",
            "word_rarity": "Counted in the chosen reports only, so nothing outside them is read.",
        },
    }


def searching() -> dict:
    return {
        "candidates_per_search": search.CANDIDATES,
        "merge_method": "Reciprocal rank fusion",
        "merge_k": search.MERGE_K,
        "places": search.PLACES,
        "places_per_search": search.PLACES // 2,
        "left_over_places": "Filled from the merged ranking.",
        "places_per_subject": search.SUBJECT_PLACES,
        "several_subjects": "If the question names several subjects, each is searched on its own.",
        "statements_added": f"For each subject named, or the only one in the chosen reports, its {', '.join(STATEMENTS)} are added to the "
        "chunks found, if its reports have them: for the years in the question, or else the newest.",
        "statements_found_by": "The official data tags on their figures, listed in rules.json. The "
        "printed title is used only if no table has the tags, as in a PDF. If more words follow the "
        "title, the table must also have the usual rows. The longest such table is taken.",
        "most_subjects": default("max_subjects"),
        "subject_filter": "If the question names a subject, such as a company, or its short code, "
        "only the reports on it are searched. Otherwise all the chosen reports are.",
    }


def answering() -> dict:
    return {
        "model": default("llm_model"),
        "temperature": None,
        "temperature_note": "Not set, so the model's own default applies.",
        "max_reply_tokens": Settings.model_fields["llm_reply_tokens"].default,
        "prompt_rules": re.findall(r"^- (.+)$", ask.INSTRUCTIONS, re.MULTILINE),
        "code_checks": [
            "The answer cites at least one passage.",
            "Every cited passage was really given to the model.",
            "Every number in the answer appears in a cited passage.",
            "For a calculation, every figure is printed in the passage it names.",
            "Numbers are read the way the report prints them. An unclear one is not used in a sum.",
            "A figure from a chart never counts as checked, and is never used in a sum.",
            "Where a heading gives the year, the figure sits under the right one.",
        ],
        "private_providers_only": default("private_providers_only"),
        "if_a_check_fails": "The answer is shown with a warning.",
        "saved_for_hours": default("saved_answer_hours"),
        "saved_for_whom": "People with exactly the same groups, on the same version of the same reports.",
    }


def search_score(result: dict, ids: set[int]) -> dict | None:
    """How many questions had a right page in reach, for each way of searching."""
    if "answer_search_model" not in result:
        found = [row["found"] for row in result["search"] if row["id"] in ids]
        if len(found) < len(ids):
            return None
        return {way: sum(row[way] is not None for row in found) for way in found[0]}
    # A model comparison: the first row is keyword search, the others are one model each.
    rows = result["search"][:1]
    rows += [row for row in result["search"] if row["model"] == default("embedding_model")]
    for group in result["question_counts"]:
        scores = {mode: row[mode][group] for row in rows for mode in search.MODES if mode in row}
        if all({int(number) for number in score["ranks"]} == ids for score in scores.values()):
            return {f"{mode}, 5": score["top_5"] for mode, score in scores.items()}
    return None


def answer_score(result: dict, ids: set[int]) -> dict | None:
    """The default model's saved answers to these questions."""
    answers = result["answers"]
    if "answer_search_model" in result:
        answers = next((r["answers"] for r in answers if r["model"] == default("llm_model")), [])
    answers = [answer for answer in answers if answer["id"] in ids and "cost" in answer]
    if len(answers) < len(ids):
        return None
    graded = all("problems" in answer for answer in answers)
    return {
        "model": answers[0]["model"],
        "questions": len(answers),
        "passed": sum(not answer["problems"] for answer in answers) if graded else None,
        "refused": sum(answer["refused"] for answer in answers),
        "average_cost": round(sum(answer["cost"] for answer in answers) / len(answers), 6),
        "median_seconds": round(float(np.median([answer["seconds"] for answer in answers])), 2),
    }


def latest_score(questions: list[dict], results: list[tuple[str, dict]]) -> dict:
    """The newest results that cover the whole set. "old, 8" means the first 8 places."""
    answerable = {question["id"] for question in questions if question["pages"]}
    everything = {question["id"] for question in questions}
    score = {"search": None, "answers": None}
    for name, result in results:
        reached = search_score(result, answerable)
        if reached and not score["search"]:
            score["search"] = {
                "file": name,
                "questions": len(answerable),
                "right_page_found": reached,
            }
        answers = answer_score(result, everything)
        if answers and not score["answers"]:
            score["answers"] = {"file": name} | answers
    return score


def access() -> dict:
    """Who may do and see what in the demo, and the limits on uploads and spending."""
    managers = {role["name"] for role in DEMO["roles"] if role["may_manage_reports"]}
    return {
        "types": [
            {
                "type": kind["name"],
                "role": kind["role"],
                "may_manage_reports": kind["role"] in managers,
                "groups": kind["groups"],
            }
            for kind in DEMO["types"]
        ],
        "upload_megabytes": default("upload_megabytes"),
        "daily_spending_limit": default("daily_spending_limit"),
        "daily_limit_per_person": default("daily_limit_per_person"),
    }


def database_test() -> dict | None:
    """The newest saved comparison of Postgres with the search it replaced."""
    return read_json(max((RESULTS / "database").glob("postgres-*.json"), default=Path()))


TYPE_NAMES = {
    "lookup": "Plain lookups",
    "everyday": "Everyday words",
    "calculation": "Calculations",
    "comparison": "Comparing two companies",
    "unanswerable": "Should be refused",
}


def stepping() -> dict:
    """The agent, for questions that take several steps."""
    settings = {
        name: field.default
        for name, field in Settings.model_fields.items()
        if name.startswith("agent_")
    }
    return {
        "tools": {name: what for name, (what, _) in TOOLS.items()},
        "limits": settings,
        "loop": "The model picks the next tools, code runs them and adds the results to the "
        "message, until the model answers or a limit is reached.",
        "chained_results": "Each result gets an id. A later calculation uses its exact value, and "
        "the answer still points to the pages behind it.",
        "when_used": "Only when the person asks for several steps. Simple questions use one pass.",
        "tried_with_a_real_model": answer_test("steps") is not None,
    }


def answer_test(name: str) -> dict | None:
    """The newest answers to a question set, without the answers themselves."""
    result = read_json(max((RESULTS / "answers").glob(f"{name}-*.json"), default=Path()))
    if not result:
        return None
    if "by_type" in result:
        scores = result["by_type"]
        order = [kind for kind in TYPE_NAMES if kind in scores]
        order += [kind for kind in scores if kind not in TYPE_NAMES]
        result["by_type"] = {TYPE_NAMES.get(kind, kind): scores[kind] for kind in order}
    return {name: value for name, value in result.items() if name != "answers"}


def evals() -> dict:
    results = read_results()
    compared = next((item for item in results if "answer_search_model" in item[1]), None)
    comparison = None
    if compared:
        name, result = compared
        hidden = {"answers", "ranks"}
        comparison = {
            "file": name,
            "date": result["date"],
            "question_counts": result["question_counts"],
            "search_models": [
                {
                    key: {
                        group: {k: v for k, v in scores.items() if k not in hidden}
                        for group, scores in value.items()
                    }
                    if key in search.MODES
                    else value
                    for key, value in row.items()
                }
                for row in result["search"]
            ],
            "answer_models": [
                {key: value for key, value in row.items() if key not in hidden}
                for row in result["answers"]
            ],
        }
    return {
        "database_test": database_test(),
        "made_up_database_test": read_json(
            max((RESULTS / "database").glob("synthetic-postgres-*.json"), default=Path())
        ),
        "larger_test": answer_test("larger"),
        "heldout_test": answer_test("heldout"),
        "agent_test": answer_test("steps"),
        "question_sets": [
            {
                "file": name,
                "questions": len(questions),
                "types": sorted({question["type"] for question in questions}),
                "latest": latest_score(questions, results),
            }
            for name, questions in read_question_sets().items()
        ],
        "model_comparison": comparison,
        "spent_in_saved_results": round(sum(result["spent"] for _, result in results), 6),
    }


# ---------- Facts from the data folder, which is not in Git ----------


def reports() -> list[dict] | None:
    made = read_json(search.INDEX / "chunks.json") or []
    rows = []
    for path in sorted((DATA / "parsed").glob("*.json")):
        report = read_json(path)
        blocks = [block for page in report["pages"] for block in page["blocks"]]
        rows.append(
            {key: report[key] for key in ("subject", "code", "period", "period_end")}
            | {
                "pages": len(report["pages"]),
                "tables": sum(block["type"] == "table" for block in blocks),
                "chunks": sum(chunk["code"] == report["code"] for chunk in made) or None,
            }
        )
    return rows or None


def chunk_sizes() -> dict | None:
    made = read_json(search.INDEX / "chunks.json")
    if not made:
        return None
    sizes = [chunks.count_tokens(chunk["text"]) for chunk in made]
    kinds = [chunk["kind"] for chunk in made]

    def summary(kind=None):
        some = [size for size, k in zip(sizes, kinds, strict=True) if kind in (None, k)]
        middle, high = np.percentile(some, [50, 95])
        return {
            "chunks": len(some),
            "min": min(some),
            "median": round(float(middle)),
            "p95": round(float(high)),
            "max": max(some),
        }

    bars = []
    for start in range(0, max(sizes) + 1, BUCKET):
        inside = [k for size, k in zip(sizes, kinds, strict=True) if start <= size < start + BUCKET]
        bars.append(
            {"from": start, "to": start + BUCKET - 1}
            | {kind: inside.count(kind) for kind in ("text", "table")}
        )
    return {
        "unit": "estimated tokens, including the words added to the front",
        "all": summary(),
        "text": summary("text"),
        "table": summary("table"),
        "tables_with_inherited_headings": sum(chunks.INHERITED in c["text"] for c in made),
        "histogram": bars,
    }


def index_files() -> dict | None:
    if not (search.INDEX / "vectors.npy").exists():
        return None
    vectors = np.load(search.INDEX / "vectors.npy")
    return {
        "built_with": read_json(search.INDEX / "details.json")["embedding_model"],
        "vectors": vectors.shape[0],
        "vector_size": vectors.shape[1],
        "normalised": bool(np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3)),
        "files": [
            {"name": path.name, "bytes": path.stat().st_size}
            for path in sorted(search.INDEX.iterdir())
        ],
    }


def examples() -> list[dict]:
    """Real questions with their saved answers. Keyword search is repeated here, as it is free."""
    made = read_json(search.INDEX / "chunks.json")
    index = search.SearchIndex(made) if made else None
    questions = {q["id"]: q for some in read_question_sets().values() for q in some}
    results = [(name, result) for name, result in read_results() if "found" in result["search"][0]]
    rows = []
    for number in EXAMPLES:
        question, saved, file, ranks = questions[number], None, None, None
        for name, result in results:
            saved = next((a for a in result["answers"] if a["id"] == number), None)
            ranks = next((r["found"] for r in result["search"] if r["id"] == number), None)
            if saved:
                file = name
                break
        rows.append(
            {
                "question": question["question"],
                "right_pages": question["pages"],
                "keyword_top": index
                and [
                    {
                        "rank": rank,
                        "id": chunk["id"],
                        "subject": chunk["subject"],
                        "page": chunk["printed_page"],
                        "kind": chunk["kind"],
                        "snippet": " ".join(chunk["text"].split("\n", 1)[1].split())[: SNIPPET - 1],
                    }
                    for rank, chunk in enumerate(
                        index.search(question["question"], 5, "keyword"), start=1
                    )
                ],
                "meaning_top": None,
                "chosen": None,
                "note": "Search by meaning and the chosen passages were not saved in the run.",
                "right_page_rank": ranks,
                "file": file,
            }
            | {
                key: saved and saved[key]
                for key in ("answer", "refused", "cited", "warnings", "model", "cost", "seconds")
            }
        )
    return rows


# ---------- Output ----------


def facts_from_git() -> dict:
    return {
        "chunking": chunking(),
        "indexing": indexing(),
        "search": searching(),
        "answering": answering(),
        "agent": stepping(),
        "access": access(),
        "evals": evals(),
    }


def facts_from_data() -> dict:
    return {
        "reports": reports(),
        "chunk_sizes": chunk_sizes(),
        "index_files": index_files(),
        "examples": examples(),
    }


def write_facts() -> None:
    facts = {"generated": f"{datetime.now(UTC):%Y-%m-%d}"} | facts_from_git() | facts_from_data()
    OUTPUT.parent.mkdir(exist_ok=True)
    text = json.dumps(facts, ensure_ascii=False, indent=1)
    note = "// Generated by: uv run python -m app.explainer (do not edit)\n"
    OUTPUT.write_text(f"{note}{START}{text};\n", encoding="utf-8", newline="\n")
    print("Updated docs/data.js")


if __name__ == "__main__":
    write_facts()
