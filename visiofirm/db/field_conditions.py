"""Filters on stored field values, as SQL.

Filters such as ``attr.occluded=true`` compile to JSON expressions that work on
SQLite and PostgreSQL alike.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sqlalchemy import ColumnElement, Float, and_, case, cast, exists, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB

from visiofirm.core.fields import AttributeDef
from visiofirm.core.fields.kinds import BOOL_TYPES, NUMBER_TYPES
from visiofirm.errors import ValidationFailed


def attribute_conditions(
    column: ColumnElement[str | None],
    filters: Sequence[tuple[str, str]],
    defs_by_key: Mapping[str, Sequence[AttributeDef]],
    dialect: str,
) -> list[ColumnElement[bool]]:
    """Compile ``(key, text)`` attribute filters into SQL conditions on ``column``.

    A key may be declared with different types by different classes; each
    declaration the filter value fits is OR-ed, and the filters are AND-ed.
    """
    condition_for = _postgresql_condition if dialect == "postgresql" else _sqlite_condition
    conditions: list[ColumnElement[bool]] = []
    for key, raw in filters:
        defs = defs_by_key.get(key)
        if not defs:
            raise ValidationFailed("Unknown attribute filter", attribute=key, known=sorted(defs_by_key))
        alternatives: list[ColumnElement[bool]] = []
        failures: list[ValidationFailed] = []
        for defn in defs:
            try:
                alternatives.append(condition_for(column, defn, raw))
            except ValidationFailed as exc:
                failures.append(exc)
        if not alternatives:
            raise failures[-1]
        chosen = alternatives[0] if len(alternatives) == 1 else or_(*alternatives)
        conditions.append(column.is_not(None) & chosen)
    return conditions


def fits(defn: AttributeDef, raw: str) -> bool:
    """Whether a filter's text can be compared with this attribute."""
    try:
        if defn.type in BOOL_TYPES:
            _bool_filter(raw)
        elif defn.type in NUMBER_TYPES:
            _number_filter(raw)
    except ValidationFailed:
        return False
    return True


def _bool_filter(raw: str) -> bool:
    lowered = raw.strip().lower()
    if lowered in ("true", "1", "yes", "on"):
        return True
    if lowered in ("false", "0", "no", "off"):
        return False
    raise ValidationFailed("A bool attribute filters on true or false", value=raw)


def _number_filter(raw: str) -> float:
    try:
        return float(raw)
    except ValueError:
        raise ValidationFailed("A number attribute filters on a number", value=raw) from None


def _postgresql_condition(
    column: ColumnElement[str | None], defn: AttributeDef, raw: str
) -> ColumnElement[bool]:
    base = cast(column, JSONB)
    value = base.op("->")(defn.key)
    text = base.op("->>")(defn.key)
    kind = func.jsonb_typeof(value)
    if defn.type == "multi":
        return and_(kind == "array", func.jsonb_exists(value, raw))
    if defn.type in BOOL_TYPES:
        return and_(kind == "boolean", text == ("true" if _bool_filter(raw) else "false"))
    if defn.type in NUMBER_TYPES:
        number = _number_filter(raw)
        return cast(case((kind == "number", text), else_=None), Float) == number
    return and_(kind == "string", text == raw)


def _sqlite_condition(column: ColumnElement[str | None], defn: AttributeDef, raw: str) -> ColumnElement[bool]:
    path = f'$."{defn.key}"'
    value = func.json_extract(column, path)
    kind = func.json_type(column, path)
    if defn.type == "multi":
        each = func.json_each(column, path).table_valued("value").alias("vf_attr")
        return and_(kind == "array", exists(select(1).select_from(each).where(each.c.value == raw)))
    if defn.type in BOOL_TYPES:
        return and_(kind.in_(("true", "false")), value == (1 if _bool_filter(raw) else 0))
    if defn.type in NUMBER_TYPES:
        number = _number_filter(raw)
        return cast(case((kind.in_(("integer", "real")), value), else_=None), Float) == number
    return and_(kind == "text", value == raw)
