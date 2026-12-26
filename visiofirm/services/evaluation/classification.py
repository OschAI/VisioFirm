"""The classes of whole images."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from visiofirm.annotypes import ProjectTask
from visiofirm.db.evaluations import Compared
from visiofirm.domain import Annotation
from visiofirm.schemas.runs import EvaluationRequest, TaskEvaluation
from visiofirm.services.evaluation.matching import confident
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


@dataclass(frozen=True, slots=True)
class _Said:
    """An image's classes, and those predicted, each with its highest confidence."""

    final: frozenset[str]
    predicted: Mapping[str, float]

    def tally(self) -> Tally:
        return Tally(len(self.final), len(self.predicted), len(self.final & self.predicted.keys()))


def measure_classes(
    task: ProjectTask, labels: Sequence[str], items: Sequence[Compared[Annotation]], asked: EvaluationRequest
) -> TaskEvaluation:
    shown = confident(items, asked.confidence_threshold)
    said = {item.item_id: _said(item) for item in shown}
    by_item = {item_id: one.tally() for item_id, one in said.items()}
    everything = total(by_item.values())
    by_class = {label: _of_class(label, said.values()) for label in labels}
    judged = [one.final == one.predicted.keys() for one in said.values() if one.final or one.predicted]
    return TaskEvaluation(
        task=task.key,
        type=task.type_key,
        metric="classification",
        ground_truth=everything.final,
        predictions=everything.predicted,
        matched=everything.right,
        precision=everything.precision,
        recall=everything.recall,
        f1=everything.f1,
        map50=rounded(mean(rounded(precision) for _, precision in by_class.values())),
        accuracy=round(sum(judged) / len(judged), 4) if judged else None,
        confidence_threshold=asked.confidence_threshold,
        classes=[
            class_metrics(label, tally, precision, precision)
            for label, (tally, precision) in by_class.items()
        ],
        confusion=_confusion(labels, list(said.values())).result(),
        items=item_counts(shown, by_item),
    )


def _said(item: Compared[Annotation]) -> _Said:
    predicted: dict[str, float] = {}
    for one in item.predicted:
        predicted[one.label] = max(predicted.get(one.label, 0.0), one.confidence or 0.0)
    return _Said(frozenset(one.label for one in item.final), predicted)


def _of_class(label: str, said: Iterable[_Said]) -> tuple[Tally, float | None]:
    """The class's tally, and its average precision."""
    final, ranked = 0, []
    for one in said:
        final += label in one.final
        if label in one.predicted:
            ranked.append((one.predicted[label], label in one.final))
    right = sum(is_right for _, is_right in ranked)
    return Tally(final, len(ranked), right), average_precision(ranked, final)


def _confusion(labels: Sequence[str], said: Sequence[_Said]) -> Confusion:
    """Each class of an image beside the prediction that is the surest, the first class of those equally sure."""
    confusion = Confusion(labels)
    for one in said:
        surest = max(labels, key=lambda label: one.predicted.get(label, -1.0)) if one.predicted else None
        for label in one.final or ([None] if surest else []):
            confusion.count(label, surest)
    return confusion
