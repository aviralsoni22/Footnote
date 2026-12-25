"""No test may write to the real database or data folder, or spend money.

The settings are changed before the app is imported, so a test that asks for them gets these.
"""

import os
import sys
from pathlib import Path

SERVER = "127.0.0.1:5433/footnote_test"  # a database the tests make and drop themselves
DATA = Path(__file__).resolve().parents[2] / "data"

os.environ |= {
    "DATABASE_URL": f"postgresql://footnote_app@{SERVER}",
    "DATABASE_OWNER_URL": f"postgresql://footnote_owner@{SERVER}",
    "OPENROUTER_API_KEY": "",
}


def refuse_writing_to_data(event: str, details: tuple) -> None:
    if event != "open" or not isinstance(details[0], (str, os.PathLike)):
        return
    path, mode, _ = details
    if set(mode or "") & set("wax+") and DATA in Path(path).resolve().parents:
        raise PermissionError(f"A test tried to write {path}. Use tmp_path.")


sys.addaudithook(refuse_writing_to_data)
