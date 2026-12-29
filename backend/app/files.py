"""Read an uploaded file safely. What it is comes from its content, never from its name.

A PDF comes from outside and is read by a large C library, which can crash, hang or fill the memory.
So a program of its own reads it, without our keys, and is stopped if it takes too long.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from lxml import etree

from app.config import Settings
from app.reports import Unreadable, read_report

NOT_READ = (
    "It could not be read safely. If it opens on your computer, save it as a new PDF and try again."
)
TOO_LONG = "It took too long to read. Split it into smaller files and add those."
NOT_WEB_PAGE = "It is not a complete web page file, so it could not be read."
NOT_PDF = "Its name ends in .pdf, but it is not a PDF file."


def read_file(name: str, content: bytes, settings: Settings) -> dict:
    """The report in the file, as read_report() gives it. Raises Unreadable."""
    if b"%PDF-" in content[:1024]:
        return {"source": name, **run_reader(content, settings)}
    if name.lower().endswith(".pdf"):
        raise Unreadable(NOT_PDF)
    try:
        return read_report(name, content)
    except (etree.XMLSyntaxError, ValueError):
        raise Unreadable(NOT_WEB_PAGE) from None


def run_reader(content: bytes, settings: Settings) -> dict:
    limits = [str(settings.pdf_pages), str(settings.pdf_memory_mb)]
    try:
        done = subprocess.run(
            [sys.executable, "-m", "app.pdf", *limits],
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
