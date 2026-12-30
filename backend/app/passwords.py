"""What makes a password good enough, and how it is kept: only as an Argon2id hash."""

import secrets
import unicodedata
from pathlib import Path
from threading import Semaphore

import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.config import Settings

APP_NAME = "footnote"
COMMON = Path(__file__).with_name("common_passwords.txt").read_text(encoding="utf-8").split()
MOST_CHARACTERS = 200  # longer ones are refused, never cut
LEAST_DIFFERENT = 5
LONGEST_WAIT_SECONDS = 5


class BadPassword(Exception):
    """Why a new password is refused, for the person who chose it."""


class TooBusy(Exception):
    """Too many passwords are being checked at the same time."""


def same_form(password: str) -> str:
    """One letter can be stored in several ways, depending on the keyboard."""
    return unicodedata.normalize("NFKC", password)


def check_new(password: str, username: str, least_characters: int, old: str = "") -> None:
    """Length is what makes one hard to guess, so there is no rule about digits or signs."""
    password = same_form(password)
    if len(password) < least_characters:
        raise BadPassword(
            f"Please use at least {least_characters} characters. A few words are easy to remember."
        )
    if len(password) > MOST_CHARACTERS:
        raise BadPassword(f"Please use at most {MOST_CHARACTERS} characters.")
    if password == same_form(old):
        raise BadPassword("That is the password you have now. Please choose another.")
    left = password.casefold()
    for known in sorted([*COMMON, username.casefold(), APP_NAME], key=len, reverse=True):
        left = left.replace(known, "")
    if len(set(left)) < LEAST_DIFFERENT:
        raise BadPassword("That one is too easy to guess. Please choose another.")


def make_temporary() -> str:
    return secrets.token_urlsafe(15)


def set_password(
    connection: psycopg.Connection,
    user_id: int,
    hashed: str,
    is_temporary: bool = False,
    is_dummy: bool = False,
) -> None:
    """Every cookie the person had stops working. A dummy one works only in a demo."""
    connection.execute(
        "insert into passwords (user_id, hash) values (%s, %s) "
        "on conflict (user_id) do update set hash = excluded.hash, set_at = now()",
        [user_id, hashed],
    )
    connection.execute(
        "update users set must_change_password = %s, is_dummy = %s, session_version = session_version + 1 "
        "where id = %s",
        [is_temporary, is_dummy, user_id],
    )


class Hasher:
    def __init__(self, settings: Settings):
        self.argon = PasswordHasher(
            time_cost=settings.password_rounds,
            memory_cost=settings.password_memory_kib,
            parallelism=settings.password_lanes,
        )
        self.turns = Semaphore(settings.passwords_at_once)
        self.nobody = self.argon.hash(secrets.token_hex())

    def hash(self, password: str) -> str:
        return self.in_turn(self.argon.hash, same_form(password))

    def matches(self, saved: str | None, password: str) -> bool:
        """Without a saved hash it checks another one, so a name that does not exist takes as long."""
        try:
            self.in_turn(self.argon.verify, saved or self.nobody, same_form(password))
        except VerifyMismatchError:
            return False
        return saved is not None

    def is_old(self, saved: str) -> bool:
        """It was made with other settings than we use now."""
        return self.argon.check_needs_rehash(saved)

    def in_turn(self, work, *given):
        """Each one takes much memory on purpose, so only a few run together."""
        if not self.turns.acquire(timeout=LONGEST_WAIT_SECONDS):
            raise TooBusy
        try:
            return work(*given)
        finally:
            self.turns.release()
