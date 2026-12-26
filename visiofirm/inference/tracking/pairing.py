"""Which objects of two frames are the same."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from visiofirm.domain import BBox


class Placed(Protocol):
    @property
    def label(self) -> str: ...

    @property
    def box(self) -> BBox | None: ...


def match(first: Sequence[Placed], second: Sequence[Placed]) -> list[tuple[int, int]]:
    """Pair the same objects on two frames: same label, nearest centre first.

    Index order cannot be trusted -- a person edits keyframes in any order --
    and an object missing from one side simply has no pair.
    """
    free = {j: box for j, other in enumerate(second) if (box := other.box) is not None}
    pairs = []
    for i, one in enumerate(first):
        if one.box is None:
            continue
        near = [
            (_centre_distance(one.box, box), j) for j, box in free.items() if second[j].label == one.label
        ]
        if near:
            _, j = min(near)
            del free[j]
            pairs.append((i, j))
    return pairs


def _centre_distance(a: BBox, b: BBox) -> float:
    return abs(a.x + a.width / 2 - b.x - b.width / 2) + abs(a.y + a.height / 2 - b.y - b.height / 2)
