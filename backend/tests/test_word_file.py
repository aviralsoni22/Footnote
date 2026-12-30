"""Opening Word files safely, and the numbers of their lists."""

import io
import zipfile

import pytest

from app import word_file
from app.reports import Unreadable
from app.word_file import DAMAGED, MACROS, NOT_WORD, TOO_LARGE, WordFile
from app.word_lists import Lists, in_letters
from tests.make_docx import NAMES, WORD, make_docx, p

FILE = make_docx(p("Hello"))


def test_the_text_and_the_parts_beside_it_are_found():
    file = WordFile(FILE)
    assert file.body.findtext(".//{*}t") == "Hello"
    assert len(file.beside("styles.xml")) > 0
    assert len(file.beside("numbering.xml")) == 0  # not in the file


def zip_of(**files) -> bytes:
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as file:
        for name, content in files.items():
            file.writestr(name, content)
    return made.getvalue()


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (make_docx(p("x"), kind="application/vnd.ms-word.document.macroEnabled.main+xml"), MACROS),
        (make_docx(p("x"), kind=WORD.replace("wordprocessingml", "spreadsheetml")), NOT_WORD),
        (zip_of(a="b"), NOT_WORD),
        (FILE[:200], DAMAGED),
        (make_docx("<w:p>"), DAMAGED),
    ],
)
def test_other_and_damaged_files_are_refused(content, reason):
    with pytest.raises(Unreadable) as error:
        WordFile(content)
    assert str(error.value) == reason


def test_a_small_zip_that_unpacks_to_a_huge_file_is_refused(monkeypatch):
    content = make_docx(p("0" * 1_000_000))
    assert len(content) < 10_000
    monkeypatch.setattr(word_file, "MOST_UNPACKED", 500_000)
    with pytest.raises(Unreadable, match=TOO_LARGE):
        WordFile(content)


def test_nothing_outside_the_file_is_read(tmp_path):
    (tmp_path / "secret.txt").write_text("a secret")
    where = (tmp_path / "secret.txt").as_uri()
    body = "<w:p><w:r><w:t>Hello &file;</w:t></w:r></w:p>"
    start = f'<!DOCTYPE d [<!ENTITY file SYSTEM "{where}">]>'
    document = f"{start}<w:document {NAMES}><w:body>{body}</w:body></w:document>"
    types = f'<Types><Override PartName="/word/document.xml" ContentType="{WORD}"/></Types>'
    content = zip_of(**{"[Content_Types].xml": types, "word/document.xml": document})
    assert "secret" not in "".join(WordFile(content).body.itertext()).replace("&file;", "")


def lists(*levels: tuple[str, str], more: str = "") -> Lists:
    made = "".join(
        f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val="{kind}"/><w:lvlText w:val="{text}"/></w:lvl>'
        for n, (kind, text) in enumerate(levels)
    )
    numbering = f'<w:abstractNum w:abstractNumId="0">{made}</w:abstractNum>'
    numbering += f'<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>{more}'
    return Lists(WordFile(make_docx(p("x"), numbering=numbering)).beside("numbering.xml"))


def test_items_are_numbered_as_word_prints_them():
    found = lists(("decimal", "%1."), ("lowerLetter", "%1.%2)"), ("bullet", "o"))
    marks = [found.mark("1", level) for level in (0, 0, 1, 1, 2, 0, 1)]
    assert marks == ["1.", "2.", "2.a)", "2.b)", "•", "3.", "3.a)"]
    assert found.mark("7", 0) == found.mark(None, 0) == ""  # no such list


def test_a_list_can_start_again():
    again = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
    more = f'<w:num w:numId="2"><w:abstractNumId w:val="0"/>{again}</w:num>'
    found = lists(("upperRoman", "%1"), more=more)
    assert [found.mark(n, 0) for n in "11122"] == ["I", "II", "III", "I", "II"]


def test_letters_go_on_after_z():
    assert [in_letters(n, "lowerLetter") for n in (1, 26, 27)] == ["a", "z", "aa"]
    assert in_letters(1994, "upperRoman") == "MCMXCIV"
