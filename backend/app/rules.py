"""What differs by kind of report or by language, read from rules.json. Add to it there, not here."""

import json
import re
from pathlib import Path

RULES = json.loads(Path(__file__).with_name("rules.json").read_text(encoding="utf-8"))
REPORT_TYPES = RULES["report_types"]
UNKNOWN_TYPE = RULES["unknown_type"]
STATEMENTS = RULES["statements"]

SCALES = {name: scale["size"] for name, scale in RULES["scales"].items()}
# "in millions", also as "in millions of euros" and "in EUR million".
UNITS_NOTE = re.compile(rf"\bin (?:[^\s\d]{{1,3}} )?({'|'.join(SCALES)})s?\b", re.IGNORECASE)
CURRENCY_SIGN = r"[$£¥\u20a0-\u20cf]"  # the last part is Unicode's own block of currency signs
NAME_ENDING = re.compile(rf"\b(?:{'|'.join(RULES['name_endings'])})\b\.?", re.IGNORECASE)

# June 30, 2026, also as 30 June 2026, 30.06.2026 and 2026-06-30.
MONTH, DAY = rf"(?:{'|'.join(RULES['months'])})\b\.?", r"\d{1,2}(?:st|nd|rd|th|\.)?"
DATE = re.compile(
    rf"\b(?:{MONTH} {DAY}(?!\S*\d)|{DAY} {MONTH})(?:,? \d{{4}}\b)?"
    r"|\b\d{1,2}([./-])\d{1,2}\1\d{4}\b|\b\d{4}-\d\d-\d\d\b"
)


def rules_for(report_type: str) -> dict:
    """An unlisted type has no extras: no known sections, and nothing it must contain."""
    plain = {"period_name": "period", "id_mark": "".join(re.findall(r"\w", report_type))}
    return REPORT_TYPES.get(report_type, plain)


def currency_in(text: str) -> str:
    """The currency an amount is given in, as a sign or a code, or "" if it is not money."""
    if sign := re.search(CURRENCY_SIGN, text):
        return sign[0]
    for currency, names in RULES["currencies"].items():
        if re.search(rf"\b(?:{'|'.join(names)})\b", text, re.IGNORECASE):
            return currency
    return ""


def is_unit(word: str) -> bool:
    """Whether a word after a number is a currency or a scale, such as "CHF" or "Mio."."""
    word = word.strip(".,;:)").lower()
    short = {short for scale in RULES["scales"].values() for short in scale["short"]}
    return word in SCALES or word in short or bool(currency_in(word))


def currencies_printed(text: str) -> set[str]:
    """Only signs and codes in capitals: a word such as "euros" may be about something else."""
    codes = {name.upper(): c for c, names in RULES["currencies"].items() for name in names}
    found = {codes[word] for word in re.findall(r"\b[A-Z]{3}\b", text) if word in codes}
    return found | set(re.findall(CURRENCY_SIGN, text))


def says_scale(text: str, scale: str) -> bool:
    """Whether a passage uses this scale, in full or short, as in "€m" or "5.2 bn"."""
    if scale in text.lower():
        return True
    short = "|".join(RULES["scales"][scale]["short"])
    before = rf"(?:{CURRENCY_SIGN}|\b[A-Z]{{3}}|\d) ?"
    return bool(short) and bool(re.search(rf"{before}(?i:{short})\b", text))
