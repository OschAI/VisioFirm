"""One item's value in one custom column, worked out from what was read of the item."""

from __future__ import annotations

import json
from collections.abc import Sequence
from itertools import combinations
from statistics import fmean

from pydantic import JsonValue

from visiofirm.annotypes.agreement import f1, field_score
from visiofirm.core.fields import DATE_TYPES, AttributeDef, clean_value, instant_or_none
from visiofirm.core.fields.kinds import BOOL_TYPES, NUMBER_TYPES
from visiofirm.db.columns.items import Item, ItemBatch, LabelledObject
from visiofirm.schema.document import (
    AggregateColumnSource,
    AgreementColumnSource,
    CountColumnSource,
    FieldColumnSource,
    MetaColumnSource,
    PredictionColumnSource,
)
from visiofirm.schemas.images import ColumnValueOut
from visiofirm.schemas.labels import ProjectColumnOut


def column_value_of(batch: ItemBatch, item: Item, column: ProjectColumnOut) -> ColumnValueOut:
    """``num`` is what filters and sorts compare, ``text`` what is shown; neither when there is no value."""
    source = column.source
    if isinstance(source, FieldColumnSource):
        return _field_value(batch, item, source.field, column.format)
    if isinstance(source, MetaColumnSource):
        return _dated(_shown(item.meta.get(source.meta), column.format), column.format)
    if isinstance(source, CountColumnSource):
        chosen = _objects(batch, item, source.task, source.cls)
        return ColumnValueOut() if chosen is None else _count(len(chosen))
    if isinstance(source, AggregateColumnSource):
        chosen = _objects(batch, item, source.task, source.cls)
        return ColumnValueOut() if chosen is None else _aggregate(source, chosen)
    if isinstance(source, AgreementColumnSource):
        return _score(_agreement(batch, item, source), column.format)
    return _of_predictions(batch, item, source, column.format)


# ------------------------------------------------------------------- numbers
def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.4g}"


def _score(value: float | None, fmt: str) -> ColumnValueOut:
    if value is None:
        return ColumnValueOut()
    return ColumnValueOut(num=value, text=f"{round(value * 100)}%" if fmt == "percent" else _number(value))


def _count(count: int) -> ColumnValueOut:
    return ColumnValueOut(num=float(count), text=str(count))


def _share(part: int, whole: int) -> ColumnValueOut:
    return ColumnValueOut(num=part / whole, text=f"{part} / {whole}") if whole else ColumnValueOut(text="–")


def _yes_or_no(value: bool) -> ColumnValueOut:
    return ColumnValueOut(num=1.0 if value else 0.0, text="true" if value else "false")


# -------------------------------------------------------- fields and metadata
def _dated(value: ColumnValueOut, fmt: str) -> ColumnValueOut:
    """A date's ``num`` is its moment."""
    return ColumnValueOut(num=instant_or_none(value.text), text=value.text) if fmt in DATE_TYPES else value


def _field_value(batch: ItemBatch, item: Item, key: str, fmt: str) -> ColumnValueOut:
    answers = item.responses.get(0, {})
    defn = batch.fields.get(key)
    if defn is None:  # the field was removed and its answers kept
        value = answers.get(key)
        return ColumnValueOut(text=None if value is None else str(value))
    value = answers[key] if key in answers else _default(defn, item)
    return ColumnValueOut() if value is None else _dated(_answer(defn, value, fmt), fmt)


def _answer(defn: AttributeDef, value: JsonValue, fmt: str) -> ColumnValueOut:
    if defn.type in BOOL_TYPES:
        return _yes_or_no(bool(value))
    if defn.type in NUMBER_TYPES and isinstance(value, (int, float)) and not isinstance(value, bool):
        return _score(float(value), fmt)
    if defn.type == "multi" and isinstance(value, list):
        return ColumnValueOut(text=", ".join(str(choice) for choice in value))
    return ColumnValueOut(text=str(value))


def _default(defn: AttributeDef, item: Item) -> JsonValue:
    """What a field starts as, where nobody answered it."""
    value = defn.default if defn.default_from is None else item.meta.get(defn.default_from[len("meta.") :])
    if value is None:
        return None
    try:
        return clean_value(defn, value)
    except ValueError:
        return None


def _shown(value: JsonValue, fmt: str) -> ColumnValueOut:
    """A value of the metadata, which has no definition."""
    if value is None:
        return ColumnValueOut()
    if isinstance(value, bool):
        return _yes_or_no(value)
    if isinstance(value, (int, float)):
        return _score(float(value), fmt)
    if isinstance(value, (list, dict)):
        return ColumnValueOut(text=json.dumps(value, separators=(",", ":"), sort_keys=True))
    return ColumnValueOut(text=value)


# ------------------------------------------------------------------- objects
def _objects(batch: ItemBatch, item: Item, task_key: str, label: str | None) -> list[LabelledObject] | None:
    """The item's objects of a task, of one class if it is named; ``None`` without such a task."""
    task = batch.active_task(task_key)
    if task is None:
        return None
    drawn = item.timeline if task.timeline else item.objects
    return [one for one in drawn if one.task_id == task.task_id and (label is None or one.label == label)]


def _aggregate(source: AggregateColumnSource, objects: list[LabelledObject]) -> ColumnValueOut:
    if source.op == "count":
        return _count(len(objects))
    if source.op in ("text_count", "text_ratio"):
        read = sum(1 for one in objects if one.text and one.text.strip())
        return _count(read) if source.op == "text_count" else _share(read, len(objects))
    if not source.field:
        return ColumnValueOut()
    values = [value for one in objects if (value := one.values.get(source.field)) is not None]
    if source.op == "ratio":
        return _share(sum(1 for value in values if value), len(objects))
    numbers = [float(value) for value in values if isinstance(value, (bool, int, float))]
    if not numbers:
        return ColumnValueOut()
    if source.op == "sum":
        whole = sum(numbers)
    elif source.op in ("min", "max"):
        whole = min(numbers) if source.op == "min" else max(numbers)
    else:
        whole = fmean(numbers)
    return ColumnValueOut(num=whole, text=_number(whole))


def _of_predictions(batch: ItemBatch, item: Item, source: PredictionColumnSource, fmt: str) -> ColumnValueOut:
    task = batch.tasks.get(source.task)
    confidences = [
        prediction.confidence
        for prediction in item.predictions
        if task is not None
        and prediction.task_id == task.task_id
        and source.run_id in (None, prediction.run_id)
    ]
    if source.stat == "count":
        return _count(len(confidences))
    if not confidences:
        return ColumnValueOut()
    if source.stat == "max_confidence":
        return _score(max(confidences), fmt)
    return _score(min(confidences) if source.stat == "min_confidence" else fmean(confidences), fmt)


# ----------------------------------------------------------------- agreement
def _agreement(batch: ItemBatch, item: Item, source: AgreementColumnSource) -> float | None:
    """How far those who annotated the item apart from each other agree, over every two of them."""
    if source.field is not None:
        defn = batch.fields.get(source.field)
        return None if defn is None else _field_agreement(batch, item, defn)
    task = batch.active_task(source.task)
    if task is None or batch.kind != "image":
        return None
    passes = [
        [a for a in item.drawn_by_set[set_id] if a.task_id == task.task_id] for set_id in item.submitted
    ]
    final = [a for a in item.final if a.task_id == task.task_id]
    if len(passes) < 2 and final:
        passes.append(final)
    return _mean([f1(one, other) for one, other in combinations(passes, 2)])


def _field_agreement(batch: ItemBatch, item: Item, defn: AttributeDef) -> float | None:
    if batch.kind == "image":
        sets = [set_id for set_id in item.submitted if set_id in item.responses]
        if len(sets) < 2 and 0 in item.responses:
            sets.append(0)
    else:
        sets = list(item.responses)
    answers = [item.responses[set_id].get(defn.key) for set_id in sets]
    return _mean([field_score(defn, one, other) for one, other in combinations(answers, 2)])


def _mean(scores: Sequence[float]) -> float | None:
    return fmean(scores) if scores else None
