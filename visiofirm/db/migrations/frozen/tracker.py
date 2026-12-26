"""The boxes and the pairing of ``visiofirm.tracker`` as migration 0017 used them."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class BBox:
    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        if not (self.width > 0 and self.height > 0):
            raise ValueError("Box must have positive dimensions")


class Seed(Protocol):
    label: str
    box: BBox


def _centre_distance(a: BBox, b: BBox) -> float:
    return abs(a.x + a.width / 2 - b.x - b.width / 2) + abs(a.y + a.height / 2 - b.y - b.height / 2)


def match(first: Sequence[Seed], second: Sequence[Seed]) -> list[tuple[int, int]]:
    """Pair the same objects on two frames: same label, nearest centre first."""
    free = set(range(len(second)))
    pairs = []
    for i, a in enumerate(first):
        candidates = [j for j in free if second[j].label == a.label]
        if not candidates:
            continue
        j = min(candidates, key=lambda k: _centre_distance(a.box, second[k].box))
        free.discard(j)
        pairs.append((i, j))
    return pairs
