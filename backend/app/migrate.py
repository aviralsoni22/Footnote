"""Bring the database up to date: run each file in migrations/ that it has not had yet, in order.

From the backend folder:  uv run python -m app.migrate

To change the database, add a file with the next number. Never edit one that others have run.
"""

import sys
from pathlib import Path

import psycopg

from app.config import get_settings
from app.database import StoreError, clear_errors

MIGRATIONS = Path(__file__).with_name("migrations")


def migrate(connection: psycopg.Connection, folder: Path = MIGRATIONS) -> list[str]:
    """Returns the files it ran. All of them work, or none is kept."""
    with connection.transaction():
        # Two servers starting together take turns.
        connection.execute("select pg_advisory_xact_lock(hashtext('footnote migrations'))")
        [is_old] = connection.execute(
            "select to_regclass('reports') is not null and to_regclass('migrations') is null"
        ).fetchone()
        if is_old:
            raise StoreError(
                "This database was made before numbered updates. To make it again from the saved "
                "index, run: uv run python -m app.load --fresh"
            )
        connection.execute(
            "create table if not exists migrations "
            "(name text primary key, done_at timestamptz not null default now())"
        )
        done = {name for [name] in connection.execute("select name from migrations").fetchall()}
        new = [path for path in sorted(folder.glob("*.sql")) if path.name not in done]
        for path in new:
            try:
                connection.execute(path.read_text(encoding="utf-8"))
            except psycopg.errors.InsufficientPrivilege as error:
                raise StoreError(
                    f"The database owner may not do all of {path.name}: {error.diag.message_primary}. "
                    "See docs/deploy.md, step 2."
                ) from error
            connection.execute("insert into migrations (name) values (%s)", [path.name])
    return [path.name for path in new]


def main() -> int:
    owner = get_settings().database_owner_url.get_secret_value()
    try:
        with clear_errors(), psycopg.connect(owner, connect_timeout=5) as connection:
            done = migrate(connection)
    except StoreError as error:
        print(f"Error: {error}")
        return 1
    print(f"Ran {', '.join(done)}." if done else "The database is up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
