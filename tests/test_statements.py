"""What each step of a walk through VisioFirm asks the database is what it asked before.

The walk is in ``tools/statements``, the record in ``tests/golden/statements_*.txt``. It is compared for
the database the suite runs on: locks are only taken on PostgreSQL. A difference is either a mistake or
meant, and one that is meant is written down with ``python -m tools.statements``.
"""

from __future__ import annotations

import difflib
import os

import pytest

from tools.statements import COMMAND, golden_file, record

SERVER = os.environ.get("VISIOFIRM_DATABASE_URL", "")
BACKEND = "postgresql" if SERVER.startswith("postgresql") else "sqlite"


def test_every_step_asks_what_it_asked_before() -> None:
    now = record(SERVER if BACKEND == "postgresql" else "")
    path = golden_file(BACKEND)
    before = path.read_text(encoding="utf-8")
    if now != before:
        pytest.fail(
            f"The statements changed. If that is meant, run `{COMMAND}` (with VISIOFIRM_DATABASE_URL naming "
            f"a PostgreSQL server for that one's) and commit the difference.\n{_difference(before, now)}",
            pytrace=False,
        )


def _difference(before: str, now: str) -> str:
    """The lines that differ, under the name of their step."""
    old, new = _steps(before), _steps(now)
    said: list[str] = []
    for name in dict.fromkeys([*old, *new]):
        if old.get(name) != new.get(name):
            lines = difflib.unified_diff(old.get(name, []), new.get(name, []), n=1, lineterm="")
            said += [f"## {name}", *[line for line in lines if not line.startswith(("---", "+++", "@@"))], ""]
    return "\n".join(said) or "Only the order of the steps, or the heading of the file"


def _steps(text: str) -> dict[str, list[str]]:
    found = (step.partition("\n") for step in text.split("\n## ")[1:])
    return {name: lines.strip("\n").split("\n") for name, _, lines in found}
