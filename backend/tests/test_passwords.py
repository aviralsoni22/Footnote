"""Which passwords are good enough, and how they are kept."""

import pytest

from app.config import Settings
from app.passwords import BadPassword, Hasher, TooBusy, check_new

GOOD = "seven brown horses run"
SETTINGS = Settings(_env_file=None)
FAST = SETTINGS.model_copy(update={"password_memory_kib": 64, "password_rounds": 1})


@pytest.mark.parametrize(
    "password",
    [
        "too short",
        "passwordpassword",
        "Password12345678",
        "aaaaaaaaaaaaaaaaaaaa",
        "FootNote-FootNote-1",
        "ana.lee-ana.lee-ana.lee",
        "qwertyuiopasdfgh",
        "x y" * 100,
    ],
)
def test_a_guessable_password_is_refused(password):
    with pytest.raises(BadPassword):
        check_new(password, "ana.lee", 15)


@pytest.mark.parametrize(
    "password", [GOOD, "пять коричневых лошадей", "a password about my cat", "q" * 60 + GOOD]
)
def test_length_is_enough(password):
    check_new(password, "ana.lee", 15)


def test_the_whole_password_counts():
    hasher = Hasher(FAST)
    long = "x" * 150
    assert hasher.matches(hasher.hash(long + "1"), long + "1")
    assert not hasher.matches(hasher.hash(long + "1"), long + "2")


def test_a_letter_typed_on_another_keyboard_is_the_same():
    hasher = Hasher(FAST)
    assert hasher.matches(hasher.hash("caf\u00e9"), "cafe\u0301")


def test_nobody_has_no_password():
    hasher = Hasher(FAST)
    assert not hasher.matches(None, GOOD)


def test_a_password_made_with_weaker_settings_is_old():
    saved = Hasher(FAST).hash(GOOD)
    assert saved.startswith("$argon2id$")
    assert Hasher(SETTINGS).is_old(saved)
    assert Hasher(SETTINGS).matches(saved, GOOD)


def test_only_a_few_passwords_are_checked_together(monkeypatch):
    monkeypatch.setattr("app.passwords.LONGEST_WAIT_SECONDS", 0.01)
    hasher = Hasher(FAST.model_copy(update={"passwords_at_once": 1}))
    with hasher.turns, pytest.raises(TooBusy):
        hasher.hash(GOOD)
    assert hasher.hash(GOOD)  # the turn came back
