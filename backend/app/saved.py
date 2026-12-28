"""Saved answers: the same question, on the same reports, by people with the same access.

They are kept in Postgres, so every server shares them. Postgres also decides who may get one (see
migrations/005_saved_answers.sql). This is an extra: if it fails, the question is asked as usual.
"""

import hashlib
import json
import logging
from collections.abc import Callable
from pathlib import Path

import numpy as np
from psycopg.types.json import Jsonb

log = logging.getLogger("footnote")


def hash_of(*parts) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def hash_of_code(folder: Path = Path(__file__).parent) -> str:
    """Changes with any instruction, rule or line of code, so a new version never gives old answers."""
    return hash_of(*(path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.*"))))


CODE = hash_of_code()


def if_possible[T](work: Callable[[], T]) -> T | None:
    try:
        return work()
    except Exception as error:  # noqa: BLE001
        log.warning("Saved answers did not work: %s", type(error).__name__)  # it could quote one
        return None


def key_of(question: str, several_steps: bool, chosen) -> str | None:
    """A hash of everything that can change the answer. None if answers are not saved.

    A question must match exactly. One about 2025 is very like one about 2026, and must never get
    its answer.
    """
    library = chosen.library
    if library.settings.saved_answer_hours <= 0:
        return None
    return if_possible(
        lambda: hash_of(
            CODE,
            repr(library.settings),  # the models and every limit. Secrets print as ***
            question,
            several_steps,
            sorted((report["id"], report["version"]) for report in chosen.reports),
            sorted(chosen.other_names),
            library.groups(),
        )
    )


def find(library, key: str | None) -> dict | None:
    """The saved answer and its age in seconds, if there is one that this person may read."""

    def look() -> dict | None:
        with library.connection() as connection:
            row = connection.execute(
                "select answer, extract(epoch from now() - saved_at)::int as age from saved_answers "
                "where key = %s and saved_at > now() - make_interval(secs => %s)",
                [key, library.settings.saved_answer_hours * 3600],
            ).fetchone()
        return row and row["answer"] | {"cost": 0, "saved_seconds_ago": row["age"]}

    return if_possible(look) if key else None


def save(chosen, key: str | None, answer: dict) -> None:
    """Keep a clean answer: one with sources, and with nothing to warn about."""
    library, sources = chosen.library, answer["sources"]
    if not key or answer["refused"] or answer["warnings"] or not sources:
        return

    def write() -> None:
        forget_old(library.pool, library.settings)
        with library.connection() as connection:
            # Nothing is saved if a source was removed or made private in the meantime.
            connection.execute(
                "insert into saved_answers (key, groups, reports, cited, answer) "
                "select %s, array(select id from my_group_ids() as id order by id), %s, "
                "array_agg(passages.id), %s from passages "
                "join unnest(%s::int[], %s::text[]) as source (report_id, label) "
                "using (report_id, label) having count(*) = %s on conflict do nothing",
                [
                    key,
                    chosen.ids(),
                    Jsonb(answer),
                    [source["report_id"] for source in sources],
                    [source["id"] for source in sources],
                    len(sources),
                ],
            )

    if_possible(write)


def drop(library, key: str | None) -> None:
    """Forget one answer, because someone wants a new one."""

    def delete() -> None:
        with library.connection() as connection:
            connection.execute("delete from saved_answers where key = %s", [key])

    if key:
        if_possible(delete)


def vector_of(question: str, library, embed: Callable[[], np.ndarray]) -> np.ndarray:
    """The question as numbers: the saved ones, or else new ones from `embed`, which are saved."""
    settings = library.settings
    if settings.saved_answer_hours <= 0:
        return embed()
    key = hash_of(settings.embedding_model, settings.embedding_question_prefix, question)

    def look() -> bytes | None:
        with library.connection() as connection:
            row = connection.execute(
                "select vector from question_vectors "
                "where key = %s and saved_at > now() - make_interval(secs => %s)",
                [key, settings.saved_answer_hours * 3600],
            ).fetchone()
        return row and row["vector"]

    def write() -> None:
        forget_old(library.pool, settings)
        with library.connection() as connection:
            connection.execute(
                "insert into question_vectors (key, vector) values (%s, %s) on conflict do nothing",
                [key, vector.astype(np.float32).tobytes()],
            )

    if known := if_possible(look):
        return np.frombuffer(known, np.float32)
    vector = embed()
    if_possible(write)
    return vector


def forget_old(pool, settings) -> None:
    with pool.connection() as connection:
        connection.execute(
            "select forget_old(%s, %s)", [settings.saved_answer_hours, settings.saved_answers_most]
        )
