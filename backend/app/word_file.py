"""Open a Word file safely. It is a zip of XML files, and it comes from outside.

Only the few parts we read are unpacked, and never more than MOST_UNPACKED in all, because a small
zip can hold a huge file. Nothing the file points to is ever opened.
"""

import io
import re
import zipfile
import zlib

from lxml import etree

from app.reports import Unreadable

MOST_UNPACKED = 200_000_000  # characters

MACROS = "It can hold small programs (macros), so it is not accepted. Save it as .docx or PDF."
NOT_WORD = "It is not a Word file (.docx)."
DAMAGED = "The file is damaged or not complete, so it cannot be read."
TOO_LARGE = "It is too large to read. Split it into smaller files and add those."

MAIN = re.compile(r"application/vnd\S+wordprocessingml\.(?:document|template)\.main\+xml")


class WordFile:
    """The parts of the file as XML trees. A part that is not in the file is None."""

    def __init__(self, content: bytes):
        self.left = MOST_UNPACKED
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(content))
        except (zipfile.BadZipFile, ValueError):
            raise Unreadable(DAMAGED) from None
        types = self.part("[Content_Types].xml")
        kinds = {} if types is None else {t.get("PartName"): t.get("ContentType") for t in types}
        if any("macroEnabled" in (kind or "") for kind in kinds.values()):
            raise Unreadable(MACROS)
        main = next(
            (name for name, kind in kinds.items() if name and MAIN.fullmatch(kind or "")), None
        )
        if main is None:
            raise Unreadable(NOT_WORD)
        self.folder = main.strip("/").rpartition("/")[0]
        self.body = self.part(main.strip("/")).find("{*}body")
        if self.body is None:
            raise Unreadable(DAMAGED)

    def beside(self, name: str):
        """A part in the same folder as the text, such as styles.xml. Empty if the file has none."""
        part = self.part(f"{self.folder}/{name}".strip("/"))
        return etree.Element("missing") if part is None else part

    def part(self, name: str):
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
        try:
            with self.zip.open(name) as file:
                content = file.read(self.left + 1)
            self.left -= len(content)
            if self.left < 0:
                raise Unreadable(TOO_LARGE)
            return etree.fromstring(content, parser)
        except KeyError:
            return None
        except (zipfile.BadZipFile, zlib.error, etree.XMLSyntaxError, RuntimeError, OSError):
            raise Unreadable(DAMAGED) from None  # RuntimeError: a part with a password
        except NotImplementedError:
            raise Unreadable(DAMAGED) from None
