"""Today's breaches, and how a new count compares with them."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path

from typing_extensions import TypedDict

ROOT = Path(__file__).resolve().parents[2]

Counts = Mapping[str, Mapping[str, int]]


class Lists(TypedDict):
    exempt: list[str]
    files: dict[str, dict[str, int]]


def lists() -> Lists:
    data = tomllib.loads((ROOT / "tools/guards.toml").read_text(encoding="utf-8"))
    return Lists(exempt=data["exempt"], files=data["files"])


def compare(found: Counts, listed: Counts, where: str) -> list[str]:
    """What is worse than the list, and what the list has to be lowered for."""
    problems = []
    pairs = {(name, rule) for counts in (found, listed) for name in counts for rule in counts[name]}
    for name, rule in sorted(pairs):
        now, limit = found.get(name, {}).get(rule, 0), listed.get(name, {}).get(rule, 0)
        if now > limit:
            problems.append(f"{name}: {rule} is {now}, {limit or 'none'} allowed")
        elif now < limit:
            fix = f"lower it to {now}" if now else "remove it"
            problems.append(f"{name}: {rule} is {now}, {where} says {limit}: {fix}")
    return problems
