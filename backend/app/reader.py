"""Read one uploaded file, in a program of its own. Only app/files.py starts this.

    python -m app.reader <kind> <most pages> <most memory in MB> <file name>

The file comes in on stdin, and the report goes out on stdout as JSON.
"""

import json
import sys

from app.pdf import read_pdf
from app.reports import Unreadable
from app.text import read_text
from app.word_places import read_word

READERS = {
    "pdf": lambda content, most_pages, _: read_pdf(content, most_pages),
    "text": read_text,
    "word": read_word,
}


def main() -> None:
    kind, most_pages, memory_mb, name = sys.argv[1:]
    if sys.platform == "linux":  # where the app runs; Windows has no such limit
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (int(memory_mb) * 1_000_000,) * 2)
    try:
        report = READERS[kind](sys.stdin.buffer.read(), int(most_pages), name)
    except Unreadable as error:
        report = {"problem": str(error)}
    sys.stdout.buffer.write(json.dumps(report).encode())


if __name__ == "__main__":
    main()
