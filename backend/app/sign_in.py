"""Check who somebody is by their password, without helping a person who guesses."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from psycopg_pool import ConnectionPool

from app.config import Settings
from app.database import Library, clear_errors
from app.passwords import Hasher, check_new
from app.people import BadChange, tidy_username

WRONG = "The username or password is not right."
ENDED = "This temporary password has ended. Please ask an admin for a new one."


class SignInRefused(Exception):
    def __init__(self, message: str, wait_seconds: int = 0):
        super().__init__(message)
        self.wait_seconds = wait_seconds


@dataclass
class Door:
    """Where every password is checked, for signing in and for choosing a new one."""

    pool: ConnectionPool
    settings: Settings
    hasher: Hasher

    def check(self, typed_name: str, password: str, account: str, address: str) -> tuple[str, str]:
        """Returns the username and the saved hash. The account and address are scrambled, and count
        the tries. Either can be "", and is then not counted."""
        settings = self.settings
        limits = {
            account: settings.free_tries_per_account,
            address: settings.free_tries_per_address,
        }
        limits.pop("", None)
        wait = self.run(
            "select count_try(%s, %s::int[], %s) as result",
            [*limits], [*limits.values()], settings.longest_wait_seconds,
        )["result"]  # fmt: skip
        if wait:
            raise SignInRefused(f"Too many tries. Please wait {wait} seconds.", wait)

        try:
            username = tidy_username(typed_name)
        except BadChange:
            username = ""
        saved = self.run("select * from saved_password(%s)", username)
        if saved and saved["is_dummy"] and not settings.demo_login:
            saved = None
        # A name that does not exist, or is switched off, takes as long and says the same.
        if not self.hasher.matches(saved and saved["hash"], password):
            raise SignInRefused(WRONG)
        self.run("select forget_try(%s, %s)", account, address)

        oldest = datetime.now(UTC) - timedelta(hours=settings.temporary_password_hours)
        if saved["is_temporary"] and saved["set_at"] < oldest:
            raise SignInRefused(ENDED)
        return username, saved["hash"]

    def enter(self, typed_name: str, password: str, account: str, address: str) -> str:
        """Returns the username of somebody who gave the right password."""
        username, saved = self.check(typed_name, password, account, address)
        if self.hasher.is_old(saved):
            library = Library(self.pool, username, self.settings)
            self.replace(library, saved, password, is_new=False)
        return username

    def change(self, library: Library, old: str, new: str, account: str, address: str) -> None:
        """Choose a new password. It needs the old one, so an open computer is not enough."""
        _, saved = self.check(library.username, old, account, address)
        check_new(new, library.username, self.settings.password_least_characters, old)
        self.replace(library, saved, new, is_new=True)

    def replace(self, library: Library, saved: str, password: str, is_new: bool) -> None:
        hashed = self.hasher.hash(password)
        with library.connection() as connection:
            connection.execute("select replace_password(%s, %s, %s)", [saved, hashed, is_new])

    def run(self, query: str, *given) -> dict | None:
        with clear_errors(), self.pool.connection() as connection:
            return connection.execute(query, given).fetchone()
