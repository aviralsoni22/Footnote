"""The database (Postgres): people, reports, and keyword and meaning search over the reports.

Start it from the project folder:  docker compose up -d
Fill it from the backend folder:   uv run python -m app.load

A question is answered in this order: open a Library for the person, choose reports from it, then
search. Only chosen reports can be searched. Postgres is the one place that enforces who may read what: every
passage carries a group, and a query only gets passages of the person's own groups (see migrations/).
"""

import atexit
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from functools import lru_cache

import numpy as np
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from app import saved
from app.config import Settings, get_settings
from app.embeddings import embed
from app.rules import STATEMENTS
from app.search import (
    BM25_B,
    BM25_K1,
    CANDIDATES,
    PLACES,
    Passages,
    QuestionError,
    choose,
    words,
)

# The model gives 4,096 numbers and is made so that the first ones can be used alone. Shorter ones
# save space, and found the same right pages in our tests. The table is made for this size.
VECTOR_SIZE = 2000

PASSAGE = """
select label as id, report_id, subject, code, year, period, report_type, decimal_mark, section, kind,
       statement, page_index, printed_page, place, text
from passages join reports on reports.id = passages.report_id
"""

# BM25, as in KeywordSearch. How rare a word is and how long a passage usually is are both taken
# from the chosen reports, so nothing outside them is read. Scores are rounded so that equal ones
# stay equal, whatever order Postgres adds their parts in.
KEYWORD_SEARCH = """
with chosen as (
    select id, report_id, word_count from passages where report_id = any(%(chosen)s)
), totals as (
    select count(*)::float8 as passages, avg(word_count)::float8 as usual_length from chosen
), hits as (
    select word, passage_id, times::float8 from words
    where report_id = any(%(chosen)s) and word = any(%(words)s)
), found_in as (
    select word, count(*)::float8 as passages from hits group by word
)
select passage_id
from hits
join found_in using (word)
join chosen on chosen.id = passage_id
cross join totals
where chosen.report_id = any(%(searched)s)
group by passage_id
order by round(sum(
    ln(1 + (totals.passages - found_in.passages + 0.5) / (found_in.passages + 0.5))
    * times * (%(k1)s + 1)
    / (times + %(k1)s * (1 - %(b)s + %(b)s * word_count / usual_length))
)::numeric, 9) desc, passage_id
limit %(limit)s
"""

# ponytail: compares every vector of the searched reports, so none is missed. Add an HNSW index
# if this gets slow, well past 100 reports.
MEANING_SEARCH = """
select passage_id from vectors where report_id = any(%(searched)s)
order by embedding <=> %(vector)s::halfvec, passage_id limit %(limit)s
"""


OLD_DATABASE = "The database is empty or from an older version. Run: uv run python -m app.load"


class StoreError(Exception):
    """The database cannot be used. The message says what to do and is safe to show."""


class NotAllowed(StoreError):
    """This person may not do that. The message is safe to show to them."""


@contextmanager
def clear_errors() -> Iterator[None]:
    try:
        yield
    except (psycopg.OperationalError, PoolTimeout) as error:
        raise StoreError(
            "The database did not answer. If it is not running, start Docker Desktop, then run this "
            "in the project folder: docker compose up -d"
        ) from error
    except (
        psycopg.errors.UndefinedTable,
        psycopg.errors.UndefinedColumn,
        psycopg.errors.UndefinedFunction,
    ) as error:
        raise StoreError(OLD_DATABASE) from error


def connect(settings: Settings) -> ConnectionPool:
    """Connections for answering questions, shared by everyone who asks.

    Without prepare_threshold=None, Postgres reuses one general plan after a few searches, and ours
    went from 10 ms to 150 ms.
    """
    pool = ConnectionPool(
        settings.database_url.get_secret_value(),
        min_size=0,
        max_size=settings.database_connections,
        timeout=5,
        check=ConnectionPool.check_connection,  # the database may have been restarted or restored
        kwargs={"row_factory": dict_row, "connect_timeout": 5, "prepare_threshold": None},
        open=True,
    )
    atexit.register(pool.close)
    return pool


def count_attempt(pool: ConnectionPool, visitor: str, kind: str) -> int:
    """Count one more login or question. Returns how many this visitor made in this minute."""
    with clear_errors(), pool.connection() as connection:
        row = connection.execute(
            "select count_attempt(%s, %s) as times", [visitor, kind]
        ).fetchone()
    return row["times"]


def shorten(vectors: np.ndarray) -> np.ndarray:
    """Keep the first numbers of each vector, and bring it back to length 1."""
    short = vectors[..., :VECTOR_SIZE]
    return short / np.linalg.norm(short, axis=-1, keepdims=True)


def vector_text(vector: np.ndarray) -> str:
    return "[" + ",".join(f"{number:.6g}" for number in vector) + "]"


class Library:
    """The reports one person may see, and the pages of them that they may read."""

    def __init__(
        self,
        pool: ConnectionPool,
        username: str,
        settings: Settings,
        must_be_active: bool = True,
    ):
        self.pool = pool
        self.settings = settings
        self.username = username
        self.spender = username  # whose daily limit counts. The demo gives each visitor their own.
        try:
            with clear_errors(), pool.connection() as connection:
                person = connection.execute(
                    "select users.id, types.name as type, role, may_manage_reports, may_manage_people, session_version, must_change_password, is_dummy, is_dummy and has_passwords() as is_replaced, row_security_active('passages') as protected "
                    "from users join types on types.id = type_id join roles on roles.name = role where username = %s and (active or not %s)",
                    [username, must_be_active],
                ).fetchone()
        except psycopg.errors.InsufficientPrivilege as error:  # it did not share the roles
            raise StoreError(OLD_DATABASE) from error
        if not person:
            raise NotAllowed(f"There is no user called {username}.")
        if not person["protected"]:  # the owner of the tables would see every office's reports
            raise StoreError("DATABASE_URL must use the footnote_app user, not the owner.")
        self.user_id = person["id"]
        self.type = person["type"]
        self.role = person["role"]
        self.may_manage_reports = person["may_manage_reports"]
        self.may_manage_people = person["may_manage_people"]
        self.session_version = person[
            "session_version"
        ]  # a login cookie with another one has ended
        self.must_change_password = person["must_change_password"]
        self.is_demo = person["is_dummy"]
        self.is_replaced = person["is_replaced"]  # a demo person, where real people work now

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection]:
        """A connection that acts for this person until the end of the transaction.

        "true" ends it there, so the next person to get this connection starts with no access.
        """
        with clear_errors(), self.pool.connection() as connection:
            connection.execute(
                "select set_config('app.user_id', %s, true), set_config('statement_timeout', %s, true)",
                [str(self.user_id), f"{self.settings.database_seconds}s"],
            )
            yield connection

    def reports(self) -> list[dict]:
        """Every report this person may see. Those still loading, or that need attention, come first."""
        with self.connection() as connection:
            return connection.execute(
                "select id, subject, code, year, period, report_type, embedding_model, file_name, "
                "state, note, version, groups_of(id) as groups from reports "
                "order by state = 'Ready', subject, period, report_type"  # false first
            ).fetchall()

    def groups(self) -> list[str]:
        with self.connection() as connection:
            rows = connection.execute("select my_groups() as name order by name").fetchall()
        return [row["name"] for row in rows]

    def narrower_groups(self) -> dict[str, list[str]]:
        """For each of this person's groups, the others that can keep some of its people out."""
        with self.connection() as connection:
            rows = connection.execute("select * from narrower_groups()").fetchall()
        return {
            group: [row["narrow"] for row in rows if row["wide"] == group]
            for group in self.groups()
        }

    def page(self, report_id: int, page_index: int) -> list[dict]:
        """The passages of one page. Empty if there is no such page, or it is not theirs to see."""
        with self.connection() as connection:
            return connection.execute(
                PASSAGE + "where report_id = %s and page_index = %s order by passages.id",
                [report_id, page_index],
            ).fetchall()

    def picture(self, report_id: int, page_index: int) -> bytes | None:
        """The picture of one page, if it has one and is theirs to see."""
        with self.connection() as connection:
            found = connection.execute(
                "select picture from page_pictures where report_id = %s and page_index = %s",
                [report_id, page_index],
            ).fetchone()
        return found and found["picture"]

    def pages(self, report_id: int) -> list[dict]:
        """Each page of a report that this person may read, its group, and the sections on it."""
        with self.connection() as connection:
            return connection.execute(
                "select page_index, min(printed_page) as printed_page, min(place) as place, "
                "min(name) as readers, array_remove(array_agg(distinct section), null) as sections "
                "from passages join groups on groups.id = group_id where report_id = %s "
                "group by page_index order by page_index",
                [report_id],
            ).fetchall()

    def examples(self) -> list[dict]:
        """Questions to offer, only for reports this person may see."""
        with self.connection() as connection:
            return connection.execute(
                "select report_id, title, question, several_steps from examples "
                "join reports on reports.id = report_id order by subject, title"
            ).fetchall()

    def spend(self, dollars: float) -> tuple[float, float]:
        """Add to today's spending. Returns the new totals of the office and of this person."""
        with self.connection() as connection:
            row = connection.execute(
                "select spend(%s::numeric, %s) as totals", [dollars, self.spender]
            ).fetchone()
        office, person = row["totals"]
        return float(office), float(person)

    def choose(self, report_ids: Iterable[int]) -> "ChosenReports":
        """Fix the reports for one question. Any that this person may not see are dropped."""
        wanted = set(report_ids)
        chosen = [r for r in self.reports() if r["id"] in wanted and r["state"] == "Ready"]
        if not chosen:
            raise QuestionError("Choose at least one report that is ready.")
        if any(r["embedding_model"] != self.settings.embedding_model for r in chosen):
            raise StoreError(
                "A chosen report was loaded with another embedding model. "
                "Run: uv run python -m app.load"
            )
        with self.connection() as connection:
            names = connection.execute(
                "select code, name from names where code = any(%s)",
                [[report["code"] for report in chosen]],
            ).fetchall()
        return ChosenReports(self, chosen, [(row["code"], row["name"]) for row in names])

    def choose_all(self) -> "ChosenReports":
        return self.choose(report["id"] for report in self.reports())


class ChosenReports(Passages):
    """The only reports one question may use. Made by Library.choose, and never empty.

    The search, the added statements and the agent's tools all go through this object, so none of
    them can reach another report, whatever the model asks for.
    """

    def __init__(self, library: Library, reports: list[dict], names: list[tuple[str, str]]):
        self.other_names = names
        self.library = library
        self.reports = reports
        self.max_subjects = library.settings.max_subjects
        # A question may be searched once for each subject it names, but is paid for once.
        self.embed_question = lru_cache(maxsize=16)(
            lambda question: saved.vector_of(
                question,
                library,
                lambda: embed([question], question=True, settings=library.settings).vectors[0],
            )
        )

    def loaded(self) -> set[tuple[str, str, int]]:
        return {(r["code"], r["subject"], r["year"]) for r in self.reports}

    def some_are_private(self) -> bool:
        """Whether these reports have pages this person may not read. Never which or how many."""
        with self.library.connection() as connection:
            row = connection.execute(
                "select some_are_private(%s) as answer", [self.ids()]
            ).fetchone()
        return row["answer"]

    def about(self) -> list[dict]:
        return self.reports

    def ids(
        self, codes: Iterable[str] | None = None, years: Iterable[int] | None = None
    ) -> list[int]:
        """The chosen report ids, or only those of some subjects and years."""
        return [
            r["id"]
            for r in self.reports
            if (codes is None or r["code"] in codes) and (years is None or r["year"] in years)
        ]

    def statements(self, code: str) -> list[dict]:
        with self.library.connection() as connection:
            return connection.execute(
                PASSAGE + "where report_id = any(%s) and statement = any(%s) order by passages.id",
                [self.ids({code}), list(STATEMENTS)],
            ).fetchall()

    def search(
        self,
        question: str,
        limit: int = PLACES,
        mode: str = "balanced",
        codes: set[str] | None = None,
        years: set[int] | None = None,
    ) -> list[dict]:
        if codes is None:
            codes = self.codes_named_in(question) or None
        given = {
            "chosen": self.ids(),
            "searched": self.ids(codes, years),
            "words": list(set(words(question))),
            "k1": BM25_K1,
            "b": BM25_B,
            "limit": CANDIDATES,
        }
        queries = []
        if mode != "meaning":
            queries.append(KEYWORD_SEARCH)
        if mode != "keyword":
            queries.append(MEANING_SEARCH)
            given["vector"] = vector_text(shorten(self.embed_question(question)))
        with self.library.connection() as connection:
            rankings = []
            for query in queries:
                rows = connection.execute(query, given).fetchall()
                # A long table can appear once for each of its pieces, and its best place counts.
                rankings.append(list(dict.fromkeys(row["passage_id"] for row in rows)))
            best = choose(rankings, mode, limit)
            return connection.execute(
                PASSAGE + "where passages.id = any(%(ids)s::bigint[]) "
                "order by array_position(%(ids)s::bigint[], passages.id)",
                {"ids": best},
            ).fetchall()


def open_reports(settings: Settings | None = None) -> ChosenReports:
    """Every report the command line may use, where there is no sign-in."""
    settings = settings or get_settings()
    return Library(connect(settings), settings.command_line_user, settings).choose_all()
