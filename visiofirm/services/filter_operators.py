"""The operators each key of a filter rule takes: what is checked, and what the documentation says."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import get_args

from visiofirm.core.fields import DATE_TYPES
from visiofirm.core.fields.kinds import BOOL_TYPES, NUMBER_TYPES, AttributeType
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.filters import FilterOp

Operators = tuple[FilterOp, ...]

_NAMED: Operators = ("eq", "ne", "in", "not_in", "has")
_NUMBER: Operators = ("eq", "ne", "in", "not_in", "gte", "gt", "lte", "lt", "between")

# ``col.<key>`` is ``col``.
OPERATORS: Mapping[str, Operators] = {
    "class": (*_NAMED, "exists"),
    "attribute": (*_NAMED, "exists"),
    "tag": (*_NAMED, "contains", "exists"),
    "annotator": _NAMED,
    "reviewer": (*_NAMED, "exists"),
    "status": _NAMED,
    "stage": (*_NAMED, "exists"),
    "split": (*_NAMED, "exists"),
    "track": (*_NAMED, "exists"),
    "origin": (*_NAMED, "contains", "exists"),
    "id": _NUMBER,
    "size": _NUMBER,
    "confidence": (*_NUMBER, "exists"),
    "agreement": (*_NUMBER, "exists"),
    "comments": (*_NUMBER, "exists"),
    "objects": (*_NUMBER, "exists"),
    "predictions": (*_NUMBER, "exists"),
    "updated": ("gte", "gt", "lte", "lt", "between", "exists"),
    "text": ("eq", "ne", "contains", "exists"),
    "filename": ("eq", "ne", "in", "not_in", "contains", "exists"),
    "flagged": ("eq", "ne", "exists"),
    "similarity": ("eq",),
    "meta": (*_NUMBER, "contains", "exists"),
    "field": get_args(FilterOp),  # of these, what the type of the field takes
    "col": ("eq", "ne", "in", "gte", "gt", "lte", "lt", "contains", "has", "exists"),
}


def field_operators(kind: AttributeType) -> Operators:
    """Those of ``field`` on an item field of this type."""
    if kind == "multi":
        return (*_NAMED, "contains", "exists")
    if kind in BOOL_TYPES:
        return ("eq", "ne", "has", "exists")
    if kind in NUMBER_TYPES:
        return (*_NUMBER, "has", "exists")
    if kind in DATE_TYPES:
        return (*_NUMBER, "contains", "has", "exists")
    return get_args(FilterOp)


def operators_by_field_type() -> dict[AttributeType, Operators]:
    """For the page, whose filter builder offers these."""
    return {kind: field_operators(kind) for kind in get_args(AttributeType)}


def operator_of(key: str, op: str) -> FilterOp:
    """``op`` as an operator of ``key``; refused, with those the key takes, when it is not one."""
    return _one_of(OPERATORS[key], op, key)


def field_operator_of(name: str, kind: AttributeType, op: FilterOp) -> FilterOp:
    return _one_of(field_operators(kind), op, f"The {kind} field {name}")


def _one_of(operators: Operators, op: str, what: str) -> FilterOp:
    for each in operators:
        if each == op:
            return each
    raise ValidationFailed(
        f"{what} does not filter with {op}. It takes {listed(operators)}.", op=op, operators=list(operators)
    )


def listed(names: Sequence[str]) -> str:
    """``eq, ne and in``."""
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def operators_help() -> str:
    """Every key with its operators, for the descriptions of the API and of the assistant's tools."""
    keys: dict[Operators, list[str]] = {}
    for key, operators in OPERATORS.items():
        keys.setdefault(operators, []).append(key)
    return "; ".join(f"{', '.join(those)}: {' '.join(operators)}" for operators, those in keys.items())
