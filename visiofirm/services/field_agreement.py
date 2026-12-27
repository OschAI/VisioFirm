"""How far the participants of a comparison agree on an item's fields, field by field, and what most of them answered."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import combinations
from statistics import fmean

from pydantic import JsonValue

from visiofirm.annotypes.agreement import field_score
from visiofirm.core.fields import AttributeDef
from visiofirm.schemas.sets import FieldComparison


def compare_fields(
    fields: Sequence[AttributeDef],
    answers: Mapping[str, Mapping[str, JsonValue]],
    weights: Mapping[str, float],
) -> list[FieldComparison]:
    """Each participant's value of each field, and how alike they are, from ``{participant: {field: value}}``."""
    return [
        FieldComparison(
            field=defn.key,
            type=defn.type,
            weight=weights.get(defn.key, 1.0),
            values={participant: values.get(defn.key) for participant, values in answers.items()},
            agreement=_agreement(defn, [values.get(defn.key) for values in answers.values()]),
            merged=_merged(defn, [values.get(defn.key) for values in answers.values()]),
        )
        for defn in fields
    ]


def _agreement(defn: AttributeDef, values: Sequence[JsonValue]) -> float | None:
    """The mean of every two; ``None`` of fewer."""
    if len(values) < 2:
        return None
    return round(fmean(field_score(defn, one, other) for one, other in combinations(values, 2)), 4)


def _merged(defn: AttributeDef, values: Sequence[JsonValue]) -> JsonValue:
    """What more than half of them answered, of several options each on its own; ``None`` without such an answer."""
    if defn.type == "multi":
        chosen = [value for value in values if isinstance(value, list)]
        return [o for o in defn.options if 2 * sum(o in value for value in chosen) > len(values)] or None
    return next((value for value in values if 2 * values.count(value) > len(values)), None)
