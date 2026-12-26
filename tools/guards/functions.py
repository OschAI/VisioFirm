"""Count, per file, the functions ruff finds too complex (C901) or too long (PLR0915)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

OPTIONS = [
    "--select=C901,PLR0915",
    "--ignore-noqa",
    "--config=lint.per-file-ignores={}",
    "--output-format=json",
]


def functions(root: Path) -> dict[str, dict[str, int]]:
    command = [sys.executable, "-m", "ruff", "check", "--exit-zero", *OPTIONS, "."]
    run = subprocess.run(command, cwd=root, check=True, stdout=subprocess.PIPE, encoding="utf-8")
    found: dict[str, Counter[str]] = {}
    for breach in json.loads(run.stdout):
        path = Path(breach["filename"]).relative_to(root.resolve()).as_posix()
        found.setdefault(path, Counter())[breach["code"]] += 1
    return {path: dict(counts) for path, counts in found.items()}
