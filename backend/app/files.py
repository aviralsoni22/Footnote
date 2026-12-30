"""Read an uploaded file safely. What it is comes from its content, never from its name.

A file comes from outside, and a PDF is read by a large C library, which can crash, hang or fill the
memory. So a program of its own reads it, without our keys, and is stopped if it takes too long.
"""

import json
import os
import re
import subprocess
import sys
from codecs import BOM_UTF8
from pathlib import Path

from lxml import etree

from app.config import Settings
from app.reports import Unreadable, read_report
from app.word_file import MACROS, NOT_WORD

# What a person may add, and what the page calls it. The server and the page both use this list.
FILE_TYPES = {
    ".pdf": "PDF",
    ".docx": "Word (.docx)",
    ".txt": "text (.txt)",
    ".html": "web page (.html)",
    ".htm": "web page (.html)",
}
# Word files that are refused, and why.
REFUSED = {
    ".doc": "This is the old kind of Word file. Open it in Word, save it as .docx or PDF, and add that.",
    ".docm": MACROS,
}
OLD_OFFICE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
WEB_PAGE = re.compile(rb"\s*(<\?xml|<!doctype html|<html)", re.IGNORECASE)

NOT_READ = "It could not be read safely. If it opens on your computer, save it again, or as a PDF, and add that."
TOO_LONG = "It took too long to read. Split it into smaller files and add those."
NOT_WEB_PAGE = "It is not a complete web page file, so it could not be read."
LOCKED = "It is locked with a password. Take the password off and add it again."
NOT_PDF = "Its name ends in .pdf, but it is not a PDF file."


def read_file(name: str, content: bytes, settings: Settings) -> dict:
    """The report in the file, as read_report() gives it. Raises Unreadable."""
    if b"%PDF-" in content[:1024]:
        return {"source": name, **run_reader("pdf", name, content, settings)}
    if name.lower().endswith(".pdf"):
        raise Unreadable(NOT_PDF)
    if content.startswith(b"PK"):  # a zip, which only a Word file may be
        return {"source": name, **run_reader("word", name, content, settings)}
    if content.startswith(OLD_OFFICE):  # Word also packs a new file with a password this way
        is_locked = "EncryptedPackage".encode("utf-16-le") in content
        raise Unreadable(LOCKED if is_locked else REFUSED[".doc"])
    if name.lower().endswith(".docx"):
        raise Unreadable(NOT_WORD)
    if name.lower().endswith(".txt") and not WEB_PAGE.match(content.removeprefix(BOM_UTF8)):
        return {"source": name, **run_reader("text", name, content, settings)}
    try:
        return read_report(name, content)
    except (etree.XMLSyntaxError, ValueError):
        raise Unreadable(NOT_WEB_PAGE) from None


def run_reader(kind: str, name: str, content: bytes, settings: Settings) -> dict:
    limits = [str(settings.pdf_pages), str(settings.pdf_memory_mb)]
    try:
        done = subprocess.run(
            [sys.executable, "-m", "app.reader", kind, *limits, name],
            input=content,
            capture_output=True,
            check=False,  # a crash is answered below
            timeout=settings.pdf_seconds,
            cwd=Path(__file__).parents[1],
            # Only what Windows needs to start a program: no keys and no database address.
            env={name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ},
        )
    except subprocess.TimeoutExpired:  # run() has stopped it
        raise Unreadable(TOO_LONG) from None
    if done.returncode:
        raise Unreadable(NOT_READ)
    report = json.loads(done.stdout)
    if problem := report.get("problem"):
        raise Unreadable(problem)
    return report
