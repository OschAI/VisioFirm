"""Which prediction is of which object: how much each two of an item overlap, and the pairs that this makes."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Generic

import numpy as np
from numpy.typing import NDArray

from visiofirm.annotypes.agreement import pair_off
from visiofirm.db.evaluations import Compared, EntryT


@dataclass(frozen=True, slots=True)
class Overlaps(Generic[EntryT]):
    """An item, with how much each final entry (a row) and each prediction (a column) overlap, 0 to 1.

    A prediction of nothing that is to be found is not one too many where it is ``excused`` enough, 0 to 1.
    """

    item: Compared[EntryT]
    table: NDArray[np.float64]
    excused: NDArray[np.float64]

    def labels(self) -> set[str]:
        return {entry.label for entry in (*self.item.final, *self.item.predicted)}

    def of_label(self, label: str) -> Overlaps[EntryT]:
        """The entries of one class."""
        final = [at for at, entry in enumerate(self.item.final) if entry.label == label]
        predicted = [at for at, entry in enumerate(self.item.predicted) if entry.label == label]
        item = replace(
            self.item,
            final=[self.item.final[at] for at in final],
            predicted=[self.item.predicted[at] for at in predicted],
        )
        return Overlaps(
            item, self.table[np.ix_(final, predicted)], self.excused[np.array(predicted, dtype=int)]
        )

    def pairs(self, threshold: float) -> list[tuple[int, int]]:
        """Final entries with the prediction of each, whatever the confidence."""
        return [(final, predicted) for final, predicted, _overlap in pair_off(self.table, threshold)]

    def too_many(self, pairs: Iterable[tuple[int, int]], threshold: float) -> list[int]:
        """The predictions that are of nothing: in none of the pairs, nor excused."""
        paired = {predicted for _final, predicted in pairs}
        return [at for at, excused in enumerate(self.excused) if at not in paired and excused < threshold]

    def ranked(self, threshold: float) -> list[tuple[float, bool]]:
        """Each prediction's confidence, the surest first, and whether it is of an entry that no surer one is of.

        As COCO has it: each takes the entry it overlaps most of those that are left.
        """
        left = self.table.copy()
        found = []
        for column in sorted(range(len(self.item.predicted)), key=self._confidence, reverse=True):
            row = int(np.argmax(left[:, column])) if len(left) else None
            is_right = row is not None and bool(left[row, column] >= threshold)
            if is_right:
                left[row] = -1.0
            elif self.excused[column] >= threshold:
                continue
            found.append((self._confidence(column), is_right))
        return found

    def _confidence(self, column: int) -> float:
        return self.item.predicted[column].confidence or 0.0


def overlaps_of(item: Compared[EntryT], overlap: Callable[[EntryT, EntryT], float]) -> Overlaps[EntryT]:
    table = np.zeros((len(item.final), len(item.predicted)))
    for row, final in enumerate(item.final):
        for column, predicted in enumerate(item.predicted):
            table[row, column] = overlap(final, predicted)
    return Overlaps(item, table, np.zeros(len(item.predicted)))


def confident(items: Iterable[Compared[EntryT]], threshold: float) -> list[Compared[EntryT]]:
    """The items with the predictions of at least this confidence."""
    return [
        replace(item, predicted=[one for one in item.predicted if (one.confidence or 0.0) >= threshold])
        for item in items
    ]


def labels_of(classes: Sequence[str], items: Iterable[Compared[EntryT]]) -> list[str]:
    """The task's classes in their order, then the other labels that the items have."""
    seen = {entry.label for item in items for entry in (*item.final, *item.predicted)}
    return [*classes, *sorted(seen.difference(classes))]
