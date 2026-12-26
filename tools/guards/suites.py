"""Count, per file of the browser suites: waits for time to go by, and lines over the limit."""

from __future__ import annotations

import re
from pathlib import Path

from tools.guards.source import long, tracked

PATHS = ("tests/e2e/*.mjs", "tests/e2e/*.ts")
# The one place that lets time go by, and says when a suite may.
WAITS = "tests/e2e/waits.mjs"
# A timer that does something is none: `setTimeout(done, 500)` waits, `setTimeout(() => { on = true; }, 500)` acts.
WAIT = re.compile(r"waitForTimeout|networkidle|timers/promises|setTimeout\((?:\w+|\(\) => \w+\(\)),")


def count(source: str) -> dict[str, int]:
    return {"waits": len(WAIT.findall(source)), "lines": long(source)}


def suites(root: Path) -> dict[str, dict[str, int]]:
    found = {path: count((root / path).read_text(encoding="utf-8")) for path in tracked(root, PATHS)}
    found.get(WAITS, {}).pop("waits", None)
    return found
