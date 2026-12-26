"""Filters on custom columns: ``col.<key>[__op]=value`` parameters, and the ``col`` rules of a filter tree."""

from __future__ import annotations

from pydantic import JsonValue

from visiofirm.core.fields import DATE_TYPES
from visiofirm.db.columns.definitions import NUMERIC_FORMATS
from visiofirm.db.filters.column_values import ColumnIs, Listed
from visiofirm.db.filters.comparisons import Contains, OneOf, Present
from visiofirm.db.filters.stored_values import AsMoment, AsNumber, AsText
from visiofirm.db.filters.tree import Rule, opposite
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.filters import FilterOp, FilterRule
from visiofirm.schemas.labels import ProjectColumnOut
from visiofirm.services.filter_lookups import Lookups
from visiofirm.services.filter_operands import as_bool, as_number, as_text, moment_test, number_test
from visiofirm.services.filter_operators import operator_of

# The column's key, the operator, and the value: a text, as a parameter spells it, or a list of whole values.
ColumnFilter = tuple[str, FilterOp, str | tuple[str, ...]]


# ----------------------------------------------- a parameter, or a value by its name
def parse_column_expression(expression: str) -> ColumnFilter:
    """``col.<key>[__op]=value`` -> (key, op, value)."""
    if "=" not in expression:
        raise ValidationFailed("A column filter is col.<key>[__op]=value", filter=expression)
    left, value = expression.split("=", 1)
    return (*_named(left), value)


def column_filter_of(left: str, value: JsonValue) -> ColumnFilter:
    """The same from a value of JSON for ``col.<key>[__op]``, where a list is one."""
    key, op = _named(left)
    return key, op, _whole(key, op, value) if isinstance(value, list) else _spelt(value)


def _named(left: str) -> tuple[str, FilterOp]:
    named = left.removeprefix("col.")
    key, op = named.rsplit("__", 1) if "__" in named else (named, "eq")
    if not key:
        raise ValidationFailed("A column filter needs a column key", filter=left)
    return key, operator_of("col", op)


def _whole(key: str, op: FilterOp, values: list[JsonValue]) -> tuple[str, ...]:
    if op not in ("eq", "ne", "in"):
        raise ValidationFailed(f"A column filter with {op} takes one value, not a list", column=key)
    return tuple(map(_spelt, values))


def _spelt(value: JsonValue) -> str:
    """As a parameter spells it."""
    return str(int(value)) if isinstance(value, bool) else as_text(value, key="col")


def column_rule(find: Lookups, key: str, op: FilterOp, asked: str | tuple[str, ...]) -> Rule:
    """The rule of a parameter, which spells a list with commas, or of a list."""
    column = find.column(key)
    if isinstance(asked, tuple):
        return _compared(find, column, op, asked)
    if op == "exists":
        return _present(find, column, asked.strip().lower() in ("1", "true", "yes"))
    return _compared(find, column, op, _split(column, op, asked))


def _split(column: ProjectColumnOut, op: FilterOp, raw: str) -> tuple[str, ...]:
    dated = column.format in DATE_TYPES
    parts = tuple(part.strip() for part in raw.split(","))
    if op == "in":
        return tuple(filter(None, parts))
    if dated and op in ("eq", "ne"):
        return parts
    if op == "eq" and len(parts) > 1 and column.format not in NUMERIC_FORMATS:
        return tuple(filter(None, parts))
    return (raw,)


# --------------------------------------------------------- a rule of a tree: JSON
def with_column(rule: FilterRule) -> FilterRule:
    """A rule with the key ``col.<key>[__op]`` as the one with the key ``col``."""
    named, op = rule.key.removeprefix("col."), str(rule.op)
    if "__" in named and op == "eq":
        named, op = named.rsplit("__", 1)
    changes = {"key": "col", "op": operator_of("col", op), "column": rule.column or rule.name or named}
    return rule.model_copy(update=changes)


def column_rule_of(find: Lookups, rule: FilterRule) -> Rule:
    """The rule of a tree: a list has each value whole, commas and all."""
    named = rule.column or rule.name
    if not named:
        raise ValidationFailed("A col rule names the custom column", key=rule.key)
    column = find.column(named)
    if isinstance(rule.value, list):
        return _compared(find, column, rule.op, _whole(named, rule.op, rule.value))
    if rule.op == "exists":
        return _present(find, column, as_bool(rule.value, key=rule.key))
    if rule.value is None:
        raise ValidationFailed("The rule needs a value", key=rule.key)
    return _compared(find, column, rule.op, (_spelt(rule.value),))


# ---------------------------------------------------------------- what both ask
def _present(find: Lookups, column: ProjectColumnOut, wanted: bool) -> Rule:
    found = ColumnIs(column.id, Present(), find.items)
    return found if wanted else opposite(found)


def _compared(find: Lookups, column: ProjectColumnOut, op: FilterOp, texts: tuple[str, ...]) -> Rule:
    if op in ("eq", "ne", "in"):
        found = ColumnIs(column.id, _one_of(column, texts), find.items)
        return opposite(found) if op == "ne" else found  # what has no value differs, too
    (text,) = texts
    return ColumnIs(column.id, _with_one(column, op, text), find.items)


def _with_one(column: ProjectColumnOut, op: FilterOp, text: str) -> AsMoment | AsNumber | AsText | Listed:
    if op == "contains":
        return AsText(Contains(text))
    if op != "has":
        return _in_range(column, op, text)
    if not text.strip():
        raise ValidationFailed("A has column filter needs a value", column=column.key)
    return Listed(text.strip())


def _one_of(column: ProjectColumnOut, texts: tuple[str, ...]) -> AsMoment | AsNumber | AsText:
    key = f"col.{column.key}"
    if column.format in DATE_TYPES:
        return AsMoment(moment_test(FilterRule(key=key, op="in", value=list(texts))))
    if column.format in NUMERIC_FORMATS and all(map(_reads_as_number, texts)):
        return AsNumber(OneOf(tuple(as_number(text, key=key) for text in texts)))
    return AsText(OneOf(texts))  # of a number, what is shown, such as "3 / 4"


def _reads_as_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def _in_range(column: ProjectColumnOut, op: FilterOp, text: str) -> AsMoment | AsNumber:
    asked = FilterRule(key=f"col.{column.key}", op=op, value=text)
    return AsMoment(moment_test(asked)) if column.format in DATE_TYPES else AsNumber(number_test(asked))
