"""How sure a model is of an object: a finite number from 0 to 1, or the object is left out."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import SupportsFloat

from visiofirm.inference.detection import Found
from visiofirm.inference.ocr.reading import TextBox
from visiofirm.inference.semantic import ClassMap

# Rounding takes a sum of 32-bit numbers this far past 1.
_ROUNDING = 1e-5


def score_of(raw: SupportsFloat) -> float | None:
    """The score to store, or ``None`` for one that says nothing, such as NaN or a logit of 7."""
    score = float(raw)
    return min(1.0, max(0.0, score)) if -_ROUNDING <= score <= 1 + _ROUNDING else None


def usable(found: Sequence[Found]) -> tuple[list[Found], int]:
    """A detector's objects without those whose score can't be stored, and how many those were."""
    kept = [replace(one, score=score) for one in found if (score := score_of(one.score)) is not None]
    return kept, len(found) - len(kept)


def usable_classes(found: ClassMap) -> tuple[ClassMap, int]:
    """The same for a semantic model's classes."""
    scores = {index: score for index, raw in found.scores.items() if (score := score_of(raw)) is not None}
    lost = found.scores.keys() - scores.keys()
    names = {index: name for index, name in found.names.items() if index not in lost}
    return replace(found, names=names, scores=scores), len(lost)


def usable_texts(found: list[TextBox]) -> tuple[list[TextBox], int]:
    """The same for the texts an engine read."""
    kept = [box for box in found if score_of(box.confidence) is not None]
    return kept, len(found) - len(kept)
