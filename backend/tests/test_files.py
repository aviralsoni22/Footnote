"""What a file is comes from its content, and a PDF is read by a program that can be stopped."""

import re
import subprocess
import sys

import pytest

from app import files
from app.config import Settings
from app.files import (
    LOCKED,
    NOT_PDF,
    NOT_READ,
    NOT_WEB_PAGE,
    OLD_OFFICE,
    REFUSED,
    TOO_LONG,
    Unreadable,
    read_file,
)
from app.text import NOT_TEXT
from app.word_file import MACROS, NOT_WORD
from tests.make_docx import make_docx, p
from tests.make_pdf import make_pdf

SETTINGS = Settings(_env_file=None)
PDF = make_pdf([[(50, 700, "Rules for travel.")]], title="Travel policy 2026")


def test_a_pdf_is_known_by_its_content():
    report = read_file("policy.html", PDF, SETTINGS)
    assert (report["source"], report["subject"]) == ("policy.html", "Travel policy")
    assert report["pages"][0]["blocks"][0]["text"] == "Rules for travel."


def test_a_word_file_is_known_by_its_content():
    report = read_file("policy.txt", make_docx(p("Travel policy 2026"), p("Go.")), SETTINGS)
    assert (report["source"], report["subject"]) == ("policy.txt", "Travel policy")


def test_a_text_file_is_read_but_a_web_page_is_never_read_as_one():
    text = read_file("Travel policy 2026.txt", "Hotels cost £120.".encode("cp1252"), SETTINGS)
    assert text["pages"][0]["blocks"][0]["text"] == "Hotels cost £120."
    page = "<html><head><title>Travel policy 2026</title></head><body><p>Words</p></body></html>"
    report = read_file("policy.txt", page.encode(), SETTINGS)
    assert report["pages"][0]["blocks"][0]["text"] == "Words"


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        ("report.pdf", b"<html><body><p>Words</p></body></html>", NOT_PDF),
        ("report.html", b"<html><body>", NOT_WEB_PAGE),
        ("report.txt", b"\x89PNG\x00", NOT_TEXT),
        ("report.docx", b"plain words", NOT_WORD),
        ("report.docx", OLD_OFFICE + b"words", REFUSED[".doc"]),
        ("report.docx", OLD_OFFICE + "EncryptedPackage".encode("utf-16-le"), LOCKED),
        ("report.docx", make_docx(p("x"), kind="a/macroEnabled.main+xml"), MACROS),
        ("report.pdf", make_pdf([[]]), "It is a scan"),
    ],
)
def test_other_files_are_refused(name, content, reason):
    with pytest.raises(Unreadable, match=re.escape(reason[:30])):
        read_file(name, content, SETTINGS)


def test_reading_that_takes_too_long_is_stopped():
    with pytest.raises(Unreadable, match=TOO_LONG[:20]):
        read_file("a.pdf", PDF, SETTINGS.model_copy(update={"pdf_seconds": 0.01}))


def test_a_crash_is_a_plain_refusal_and_the_reader_gets_no_keys(monkeypatch):
    seen = {}

    def crash(command, **options):
        seen.update(options["env"])
        return subprocess.CompletedProcess(command, -11, b"", b"crashed")

    monkeypatch.setenv("OPENROUTER_API_KEY", "a-key")
    monkeypatch.setattr(files.subprocess, "run", crash)
    with pytest.raises(Unreadable, match=NOT_READ[:20]):
        read_file("a.pdf", PDF, SETTINGS)
    assert "OPENROUTER_API_KEY" not in seen


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux can limit memory")
def test_reading_cannot_use_all_the_memory():
    with pytest.raises(Unreadable, match=NOT_READ[:20]):
        read_file("a.pdf", PDF, SETTINGS.model_copy(update={"pdf_memory_mb": 40}))
