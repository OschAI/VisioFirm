"""The texts under ``golden``: what was written or read when they were made.

``VF_UPDATE_GOLDEN=1`` writes them anew. A change of them is a change for whoever reads or writes the
files, and belongs in the changelog.
"""

from __future__ import annotations

import difflib
import os
from itertools import zip_longest
from pathlib import Path

import pytest

GOLDEN = Path(__file__).parent / "golden"
SHOWN = 40
RENEW = "If that is meant: VF_UPDATE_GOLDEN=1 pytest tests/{suite}, then read the git diff and note it in the changelog."


def names_in(folder: str) -> set[str]:
    """The names of the texts there, which ``compare`` takes after the folder's."""
    root = GOLDEN / folder
    return {path.relative_to(root).with_suffix("").as_posix() for path in root.rglob("*") if path.is_file()}


def compare(name: str, found: str, *, root: Path | None = None) -> None:
    """That this text is what the file of this name has, in this suite's folder or in ``root``."""
    root = root or GOLDEN
    path = root / f"{name}.txt"
    if os.environ.get("VF_UPDATE_GOLDEN"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(found, encoding="utf-8", newline="\n")
    if not path.is_file():
        pytest.fail(f"{path} is missing: write it with VF_UPDATE_GOLDEN=1", pytrace=False)
    before = path.read_text(encoding="utf-8")
    if found != before:
        pytest.fail(
            f"{difference(name, before, found)}\n{RENEW.format(suite=root.parent.name)}", pytrace=False
        )


def difference(name: str, before: str, found: str) -> str:
    """The lines that differ, from the first file of the archive in which any does."""
    old, new = before.split("\n"), found.split("\n")
    lines = list(difflib.unified_diff(old, new, f"golden/{name}.txt", "now", n=2, lineterm=""))
    first = next(n for n, pair in enumerate(zip_longest(old, new)) if pair[0] != pair[1])
    file = next((line for line in reversed(old[: first + 1]) if line.startswith("==== ")), old[0])
    more = [f"... and {len(lines) - SHOWN} lines more"] if len(lines) > SHOWN else []
    return "\n".join([f"{name} differs first in: {file.strip('= ')}", *lines[:SHOWN], *more])
