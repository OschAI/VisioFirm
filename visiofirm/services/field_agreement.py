"""Agreement for item fields and timeline items (events and segments).

Objects have the annotation type's own metric (IoU, OKS, CER...) in
:mod:`visiofirm.services.agreement`. Item fields and timeline items get one
score per type here:

* choice / boolean: exact;
* multi: Jaccard;
* number / count: within ``tolerance`` (default 0);
* rating: within +-k (``tolerance``, default 1);
* text: 1 - CER;
* date / datetime: within ``tolerance`` days (default 0);
* events: Hungarian matching on time within 0.5 s;
* segments: Hungarian matching on temporal IoU (0.5 or more).

Weights per task and per field scale the overall score.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from itertools import combinations
from statistics import fmean
from typing import Any

import numpy as np
from pydantic import JsonValue
from scipy.optimize import linear_sum_assignment

from visiofirm.fields import AttributeDef
from visiofirm.schemas import FieldComparison, TimelineComparison

EVENT_TOLERANCE_S = 0.5
SEGMENT_MATCH_IOU = 0.5


def _parse_date(value: JsonValue) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_datetime(value: JsonValue) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def field_score(defn: AttributeDef, left: JsonValue | None, right: JsonValue | None) -> float:
    """How alike two values of one item field are, 0..1."""
    from visiofirm.services.agreement import cer

    left_missing = left is None or left == "" or left == []
    right_missing = right is None or right == "" or right == []
    if left_missing and right_missing:
        return 1.0
    if left_missing or right_missing:
        return 0.0
    if defn.type == "text":
        return max(0.0, 1.0 - cer(str(left), str(right)))
    if defn.type == "multi":
        a = {str(item) for item in left} if isinstance(left, list) else set()
        b = {str(item) for item in right} if isinstance(right, list) else set()
        union = a | b
        return len(a & b) / len(union) if union else 1.0
    if defn.type in ("number", "count"):
        if isinstance(left, bool) or isinstance(right, bool):
            return 1.0 if left == right else 0.0
        if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
            return 1.0 if left == right else 0.0
        tolerance = float(defn.tolerance or 0.0)
        return 1.0 if abs(float(left) - float(right)) <= tolerance + 1e-9 else 0.0
    if defn.type == "rating":
        if isinstance(left, bool) or isinstance(right, bool):
            return 1.0 if left == right else 0.0
        if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
            return 1.0 if left == right else 0.0
        tolerance = 1.0 if defn.tolerance is None else float(defn.tolerance)
        return 1.0 if abs(float(left) - float(right)) <= tolerance + 1e-9 else 0.0
    if defn.type == "date":
        a, b = _parse_date(left), _parse_date(right)
        if a is None or b is None:
            return 1.0 if left == right else 0.0
        tolerance = float(defn.tolerance or 0.0)
        return 1.0 if abs((a - b).days) <= tolerance else 0.0
    if defn.type == "datetime":
        a, b = _parse_datetime(left), _parse_datetime(right)
        if a is None or b is None:
            return 1.0 if left == right else 0.0
        # Treat a naive timestamp as UTC so mixed naive/aware values compare.
        if a.tzinfo is None:
            a = a.replace(tzinfo=UTC)
        if b.tzinfo is None:
            b = b.replace(tzinfo=UTC)
        tolerance = float(defn.tolerance or 0.0)
        return 1.0 if abs((a - b).total_seconds()) / 86400.0 <= tolerance + 1e-9 else 0.0
    # select (choice) and bool
    return 1.0 if left == right else 0.0


def pair_scores(
    fields: Sequence[AttributeDef],
    values: Mapping[str, Mapping[str, JsonValue]],
) -> dict[str, float | None]:
    """Mean pairwise agreement per field over ``{participant: {field: value}}``."""
    out: dict[str, float | None] = {}
    keys = list(values)
    for defn in fields:
        if len(keys) < 2:
            out[defn.key] = None
            continue
        scores = [
            field_score(defn, values[a].get(defn.key), values[b].get(defn.key))
            for a, b in combinations(keys, 2)
        ]
        out[defn.key] = round(fmean(scores), 4) if scores else None
    return out


def compare_fields(
    fields: Sequence[AttributeDef],
    values: Mapping[str, Mapping[str, JsonValue]],
    weights: Mapping[str, float] | None = None,
) -> list[FieldComparison]:
    """The Compare tab's field-by-field table: each participant's value and the agreement."""
    scores = pair_scores(fields, values)
    out: list[FieldComparison] = []
    for defn in fields:
        weight = float((weights or {}).get(defn.key, 1.0))
        out.append(
            FieldComparison(
                field=defn.key,
                type=defn.type,
                weight=weight,
                values={key: dict_map.get(defn.key) for key, dict_map in values.items()},
                agreement=scores[defn.key],
            )
        )
    return out


def weighted_overall(
    field_scores: Mapping[str, float | None],
    fields: Sequence[AttributeDef],
    weights: Mapping[str, float] | None = None,
    *,
    task_scores: Mapping[str, float | None] | None = None,
    task_weights: Mapping[str, float] | None = None,
) -> float | None:
    """A weighted mean of the scored fields and tasks; None when nothing scored."""
    total = 0.0
    weight_sum = 0.0
    for defn in fields:
        score = field_scores.get(defn.key)
        if score is None:
            continue
        weight = float((weights or {}).get(defn.key, 1.0))
        total += score * weight
        weight_sum += weight
    for task, score in (task_scores or {}).items():
        if score is None:
            continue
        weight = float((task_weights or {}).get(task, 1.0))
        total += score * weight
        weight_sum += weight
    return round(total / weight_sum, 4) if weight_sum > 0 else None


# ------------------------------------------------------------------- timeline
def _hungarian_scores(scores: list[list[float]]) -> list[tuple[int, int, float]]:
    if not scores or not scores[0]:
        return []
    matrix = np.array(scores, dtype=float)
    rows, cols = linear_sum_assignment(matrix, maximize=True)
    return [
        (int(i), int(j), float(matrix[i, j])) for i, j in zip(rows, cols, strict=True) if matrix[i, j] > 0
    ]


def _event_similarity(a: dict[str, Any], b: dict[str, Any], tolerance: float) -> float:
    delta = abs(float(a["frame"]) - float(b["frame"]))
    if delta > tolerance:
        return 0.0
    if a.get("label") != b.get("label"):
        # A match with another label still aligns the moment but is not agreement.
        return 0.25
    return 1.0


def _fields_match(
    fields_by_task_label: Mapping[tuple[str, str], Sequence[AttributeDef]],
    a: dict[str, Any],
    b: dict[str, Any],
) -> float:
    defs = fields_by_task_label.get((str(a.get("task")), str(a.get("label"))))
    if not defs:
        return 1.0
    av = a.get("values") or {}
    bv = b.get("values") or {}
    return fmean(field_score(defn, av.get(defn.key), bv.get(defn.key)) for defn in defs)


def event_agreement(
    left: Sequence[Mapping[str, Any]],
    right: Sequence[Mapping[str, Any]],
    *,
    tolerance_s: float = EVENT_TOLERANCE_S,
    fps: float = 25.0,
    fields_by_task_label: Mapping[tuple[str, str], Sequence[AttributeDef]] | None = None,
) -> float:
    """Pairwise F1 over events matched by time (Hungarian) within ``tolerance_s``."""
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    tolerance = tolerance_s * (fps if fps > 0 else 25.0)
    matrix = [[_event_similarity(dict(a), dict(b), tolerance) for b in right] for a in left]
    matched = _hungarian_scores(matrix)
    total = 0.0
    for i, j, _ in matched:
        a, b = dict(left[i]), dict(right[j])
        if a.get("label") != b.get("label"):
            continue
        total += _fields_match(fields_by_task_label or {}, a, b)
    return round(min(1.0, 2.0 * total / (len(left) + len(right))), 4)


def segment_agreement(
    left: Sequence[Mapping[str, Any]],
    right: Sequence[Mapping[str, Any]],
    *,
    fields_by_task_label: Mapping[tuple[str, str], Sequence[AttributeDef]] | None = None,
) -> float:
    """Pairwise F1 over segments matched by temporal IoU >= 0.5 (same label)."""
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    matrix: list[list[float]] = []
    for a in left:
        row: list[float] = []
        a0, a1 = float(a["frame"]), float(a["end_frame"])
        for b in right:
            if a.get("label") != b.get("label"):
                row.append(0.0)
                continue
            b0, b1 = float(b["frame"]), float(b["end_frame"])
            overlap = max(0.0, min(a1, b1) - max(a0, b0))
            union = max(a1, b1) - min(a0, b0)
            row.append(overlap / union if union > 0 else 0.0)
        matrix.append(row)
    total = 0.0
    for i, j, iou in _hungarian_scores(matrix):
        if iou < SEGMENT_MATCH_IOU:
            continue
        a, b = dict(left[i]), dict(right[j])
        total += iou * _fields_match(fields_by_task_label or {}, a, b)
    return round(min(1.0, 2.0 * total / (len(left) + len(right))), 4)


def timeline_agreement(
    kind: str,
    left: Sequence[Mapping[str, Any]],
    right: Sequence[Mapping[str, Any]],
    *,
    tolerance_s: float = EVENT_TOLERANCE_S,
    fps: float = 25.0,
    fields_by_task_label: Mapping[tuple[str, str], Sequence[AttributeDef]] | None = None,
) -> float:
    if kind == "segment":
        return segment_agreement(left, right, fields_by_task_label=fields_by_task_label)
    return event_agreement(
        left, right, tolerance_s=tolerance_s, fps=fps, fields_by_task_label=fields_by_task_label
    )


def compare_timeline(
    participants: Mapping[str, tuple[Sequence[Mapping[str, Any]], Sequence[Mapping[str, Any]]]],
    tasks: Sequence[tuple[str, str]],
    *,
    fps: float = 25.0,
    tolerance_s: float = EVENT_TOLERANCE_S,
    weights: Mapping[str, float] | None = None,
    fields_by_task_label: Mapping[tuple[str, str], Sequence[AttributeDef]] | None = None,
) -> list[TimelineComparison]:
    """Compare each event and segment task across participants' timeline items."""
    out: list[TimelineComparison] = []
    keys = list(participants)
    for task_key, kind in tasks:
        index = 0 if kind == "event" else 1
        by_key: dict[str, JsonValue] = {}
        lists: list[list[dict[str, Any]]] = []
        for key in keys:
            items = [dict(item) for item in participants[key][index] if str(item.get("task")) == task_key]
            lists.append(items)
            by_key[key] = items  # type: ignore[assignment]
        if len(keys) < 2:
            agreement = None
        else:
            scores = [
                timeline_agreement(
                    kind,
                    a,
                    b,
                    tolerance_s=tolerance_s,
                    fps=fps,
                    fields_by_task_label=fields_by_task_label,
                )
                for a, b in combinations(lists, 2)
            ]
            agreement = round(fmean(scores), 4) if scores else None
        out.append(
            TimelineComparison(
                task=task_key,
                kind="segment" if kind == "segment" else "event",
                values=by_key,
                agreement=agreement,
                weight=float((weights or {}).get(task_key, 1.0)),
            )
        )
    return out
