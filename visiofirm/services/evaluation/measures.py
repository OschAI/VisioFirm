"""Precision, recall, F1 and average precision, and what a task's evaluation says of each class and item."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean

import numpy as np

from visiofirm.db.evaluations import Compared, EntryT
from visiofirm.schemas.runs import ClassMetrics, ConfusionMatrix, ItemErrorCounts

BACKGROUND = "background"


@dataclass(slots=True)
class Tally:
    """How many entries there are, how many were predicted, and how many of those are right."""

    final: int = 0
    predicted: int = 0
    right: int = 0

    def add(self, other: Tally) -> None:
        self.final += other.final
        self.predicted += other.predicted
        self.right += other.right

    @property
    def precision(self) -> float | None:
        return round(self.right / self.predicted, 4) if self.predicted else None

    @property
    def recall(self) -> float | None:
        return round(self.right / self.final, 4) if self.final else None

    @property
    def f1(self) -> float | None:
        both = self.predicted + self.final
        return round(2 * self.right / both, 4) if both else None


def total(tallies: Iterable[Tally]) -> Tally:
    summed = Tally()
    for tally in tallies:
        summed.add(tally)
    return summed


def average_precision(ranked: Sequence[tuple[float, bool]], final: int) -> float | None:
    """The area under the curve of precision by recall, from each prediction's confidence and whether it is right.

    At a recall the precision is the best from there on. ``None`` where there is nothing to find.
    """
    if not final:
        return None
    if not ranked:
        return 0.0
    right = np.array([is_right for _, is_right in sorted(ranked, key=lambda one: -one[0])])
    precision = np.cumsum(right) / np.arange(1, len(right) + 1)
    best_from_here = np.maximum.accumulate(precision[::-1])[::-1]
    return float(best_from_here[right].sum() / final)


def mean(values: Iterable[float | None]) -> float | None:
    """Of those there are."""
    known = [value for value in values if value is not None]
    return fmean(known) if known else None


def rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


class Confusion:
    """What each final entry was predicted as; ``None`` for nothing."""

    def __init__(self, labels: Sequence[str]) -> None:
        self._labels = [*labels, BACKGROUND]
        self._at: dict[str | None, int] = {label: at for at, label in enumerate(labels)} | {None: len(labels)}
        self._matrix = [[0] * len(self._labels) for _ in self._labels]

    def count(self, final: str | None, predicted: str | None) -> None:
        self._matrix[self._at[final]][self._at[predicted]] += 1

    def result(self) -> ConfusionMatrix:
        return ConfusionMatrix(labels=self._labels, matrix=self._matrix)


def class_metrics(label: str, tally: Tally, ap: float | None, ap50: float | None) -> ClassMetrics:
    return ClassMetrics(
        label=label,
        ground_truth=tally.final,
        predictions=tally.predicted,
        tp=tally.right,
        fp=tally.predicted - tally.right,
        fn=tally.final - tally.right,
        precision=tally.precision,
        recall=tally.recall,
        f1=tally.f1,
        ap=rounded(ap),
        ap50=rounded(ap50),
    )


def item_counts(items: Sequence[Compared[EntryT]], tallies: Mapping[int, Tally]) -> list[ItemErrorCounts]:
    """Each item with something on it, by name."""
    counted = [
        (item, tallies[item.item_id]) for item in sorted(items, key=lambda one: (one.filename, one.item_id))
    ]
    return [
        ItemErrorCounts(
            item_id=item.item_id,
            filename=item.filename,
            tp=tally.right,
            fp=tally.predicted - tally.right,
            fn=tally.final - tally.right,
            ground_truth=tally.final,
            predictions=tally.predicted,
        )
        for item, tally in counted
        if tally.final or tally.predicted
    ]
