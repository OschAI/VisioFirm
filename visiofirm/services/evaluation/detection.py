"""Objects, events and segments: found, missed, one too many, and called by another name."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from visiofirm.annotypes import ProjectTask
from visiofirm.db.evaluations import Compared, EntryT
from visiofirm.schemas.runs import ClassMetrics, ConfusionMatrix, EvaluationRequest, TaskEvaluation
from visiofirm.services.evaluation.matching import Overlaps, confident, overlaps_of
from visiofirm.services.evaluation.measures import (
    Confusion,
    Tally,
    average_precision,
    class_metrics,
    item_counts,
    mean,
    rounded,
    total,
)

# Those of COCO: 0.5, 0.55 and so on to 0.95.
THRESHOLDS: tuple[float, ...] = tuple(round(0.5 + 0.05 * step, 2) for step in range(10))


def overlaps_in(
    items: Iterable[Compared[EntryT]], overlap: Callable[[EntryT, EntryT], float], asked: EvaluationRequest
) -> list[Overlaps[EntryT]]:
    """Of the predictions that are confident enough."""
    return [overlaps_of(item, overlap) for item in confident(items, asked.confidence_threshold)]


def measure_objects(
    task: ProjectTask,
    labels: Sequence[str],
    items: Sequence[Overlaps[EntryT]],
    asked: EvaluationRequest,
    *,
    metric: str,
) -> TaskEvaluation:
    having: defaultdict[str, list[Overlaps[EntryT]]] = defaultdict(list)
    for at in items:
        for label in at.labels():
            having[label].append(at.of_label(label))
    found = [_measure_class(label, having[label], asked.iou_threshold) for label in labels]
    by_item = {at.item.item_id: Tally() for at in items}
    for one in found:
        for item_id, tally in one.by_item.items():
            by_item[item_id].add(tally)
    everything = total(by_item.values())
    return TaskEvaluation(
        task=task.key,
        type=task.type_key,
        metric=metric,
        ground_truth=everything.final,
        predictions=everything.predicted,
        matched=everything.right,
        precision=everything.precision,
        recall=everything.recall,
        f1=everything.f1,
        map50=rounded(mean(one.precision_at[0.5] for one in found)),
        map50_95=rounded(mean(rounded(mean(one.precision_at[at] for one in found)) for at in THRESHOLDS)),
        iou_threshold=asked.iou_threshold,
        confidence_threshold=asked.confidence_threshold,
        classes=[one.metrics(asked.iou_threshold) for one in found],
        confusion=_confusion(labels, items, asked.iou_threshold),
        items=item_counts([at.item for at in items], by_item),
    )


@dataclass(frozen=True, slots=True)
class _Class:
    label: str
    by_item: dict[int, Tally]
    precision_at: dict[float, float | None]  # the average precision, by the overlap that is enough

    def metrics(self, threshold: float) -> ClassMetrics:
        tally = total(self.by_item.values())
        return class_metrics(self.label, tally, self.precision_at[threshold], self.precision_at[0.5])


def _measure_class(label: str, items: Sequence[Overlaps[EntryT]], threshold: float) -> _Class:
    """From the entries of the class, on the items that have some."""
    by_item = {at.item.item_id: _tally(at, threshold) for at in items}
    final = sum(tally.final for tally in by_item.values())
    precision_at = {
        enough: average_precision([one for at in items for one in at.ranked(enough)], final)
        for enough in {*THRESHOLDS, threshold}
    }
    return _Class(label, by_item, precision_at)


def _tally(at: Overlaps[EntryT], threshold: float) -> Tally:
    pairs = at.pairs(threshold)
    return Tally(len(at.item.final), len(pairs) + len(at.too_many(pairs, threshold)), len(pairs))


def _confusion(labels: Sequence[str], items: Sequence[Overlaps[EntryT]], threshold: float) -> ConfusionMatrix:
    """Matched whatever the class."""
    confusion = Confusion(labels)
    for at in items:
        pairs = at.pairs(threshold)
        final, predicted = [one.label for one in at.item.final], [one.label for one in at.item.predicted]
        for row, column in pairs:
            confusion.count(final[row], predicted[column])
        for row in set(range(len(final))).difference(row for row, _ in pairs):
            confusion.count(final[row], None)
        for column in at.too_many(pairs, threshold):
            confusion.count(None, predicted[column])
    return confusion.result()
