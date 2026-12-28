"""Which old backups deploy/backup.sh removes. Stand-ins for the Postgres programs, on made-up files."""

import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the script runs inside Linux only")
SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "backup.sh"


def names(days) -> set[str]:
    return {f"footnote-202601{day:02}-120000.{end}" for day in days for end in ("dump", "txt")}


def back_up(tmp_path, days, kept="14", psql_works=True, dump_is_whole=True) -> tuple[set[str], str]:
    """Make one more backup beside those of these days. Returns the files left, and the log."""
    folder, programs = tmp_path / "backups", tmp_path / "programs"
    for made in (folder, programs):
        made.mkdir(exist_ok=True)
    for age, name in enumerate(sorted(names(days))):
        (folder / name).write_text("made up")
        os.utime(folder / name, (2_000_000_000 - age * 1000,) * 2)  # the oldest looks the newest
    for program, line in {
        "psql": "echo x > unfinished.dump; echo x > unfinished.txt; "
        + ("" if psql_works else "exit 3"),
        "pg_restore": "" if dump_is_whole else "exit 1",
    }.items():
        (programs / program).write_text(f"#!/bin/sh\n{line}\n")
        (programs / program).chmod(0o755)
    done = subprocess.run(
        ["sh", SCRIPT, "now"],
        env={
            "PATH": f"{programs}:{os.environ['PATH']}",
            "BACKUPS_IN": str(folder),
            "BACKUPS_KEPT": kept,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode == 0) == (psql_works and dump_is_whole)
    return {path.name for path in folder.iterdir()}, done.stdout + done.stderr


def test_the_oldest_backups_go_and_other_files_stay(tmp_path):
    folder = tmp_path / "backups"
    others = {"notes.txt", "footnote-old.dump", "my-footnote-20200101-120000.dump"}
    others |= {"footnote-20200101-120000.dump.keep", "footnote-20200102-120000.dump"}
    folder.mkdir()
    for name in others - {"footnote-20200102-120000.dump"}:
        (folder / name).write_text("not ours")
    (folder / "footnote-20200102-120000.dump").mkdir()  # a folder, whatever its name

    left, log = back_up(tmp_path, range(1, 16))  # 15, and the new one makes 16
    new = {name for name in left if name > "footnote-20260201" and name.startswith("footnote-2026")}
    assert len(new) == 2  # the new copy and its counts
    assert left == names(range(3, 16)) | new | others
    assert log.count("Old backup removed") == 2 and "footnote-20260101-120000.dump" in log


def test_fewer_than_that_removes_nothing(tmp_path):
    left, log = back_up(tmp_path, range(1, 13))
    assert names(range(1, 13)) < left and "removed" not in log


@pytest.mark.parametrize("fault", [{"psql_works": False}, {"dump_is_whole": False}])
def test_a_failed_backup_removes_nothing(tmp_path, fault):
    left, log = back_up(tmp_path, range(1, 21), **fault)
    assert left == names(range(1, 21)) | {"unfinished.dump", "unfinished.txt"}
    assert "removed" not in log


@pytest.mark.parametrize("kept", ["0", "", "-3", "all"])
def test_a_wrong_number_removes_nothing(tmp_path, kept):
    left, log = back_up(tmp_path, range(1, 21), kept)
    assert names(range(1, 21)) < left and "BACKUPS_KEPT must be 1 or more" in log
