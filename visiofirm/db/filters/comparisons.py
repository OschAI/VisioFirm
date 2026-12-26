"""What a rule compares a value with, and the condition that makes of an SQL expression.

A missing value is NULL, and so is a comparison with it: a rule on a column that may be NULL says so
(see :class:`visiofirm.db.filters.tree.Rule`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Generic, Literal, TypeVar

from sqlalchemy import and_, false, func, or_
from sqlalchemy.sql import ColumnElement

V = TypeVar("V", float, str, datetime)
# What is compared: a column, or what SQL works out of several.
Expression = ColumnElement[int] | ColumnElement[float] | ColumnElement[str] | ColumnElement[datetime]
Comparison = Literal["eq", "gte", "gt", "lte", "lt"]


@dataclass(frozen=True, slots=True)
class Present:
    """There is a value, whatever it is."""


@dataclass(frozen=True, slots=True)
class Compare(Generic[V]):
    op: Comparison
    value: V


@dataclass(frozen=True, slots=True)
class Between(Generic[V]):
    """From ``low`` to ``high``, both included."""

    low: V
    high: V


@dataclass(frozen=True, slots=True)
class OneOf(Generic[V]):
    values: tuple[V, ...]


@dataclass(frozen=True, slots=True)
class Contains:
    """Text with this somewhere in it, in either case."""

    text: str


@dataclass(frozen=True, slots=True)
class Within:
    """In one of these stretches of time, in seconds since 1970."""

    spans: tuple[Between[float], ...]


NumberTest = Compare[float] | Between[float] | OneOf[float]
TextTest = Compare[str] | Between[str] | OneOf[str] | Contains
MomentTest = Compare[float] | Between[float] | Within


def compared(expr: Expression, test: Compare[V] | Between[V]) -> ColumnElement[bool]:
    if isinstance(test, Between):
        return and_(expr >= test.low, expr <= test.high)
    match test.op:
        case "eq":
            return expr == test.value
        case "gte":
            return expr >= test.value
        case "gt":
            return expr > test.value
        case "lte":
            return expr <= test.value
        case "lt":
            return expr < test.value


def number_condition(
    expr: ColumnElement[int] | ColumnElement[float], test: NumberTest
) -> ColumnElement[bool]:
    return expr.in_(test.values) if isinstance(test, OneOf) else compared(expr, test)


def moment_condition(expr: ColumnElement[float], test: MomentTest) -> ColumnElement[bool]:
    if isinstance(test, Within):
        return or_(false(), *(compared(expr, span) for span in test.spans))
    return compared(expr, test)


def text_condition(expr: ColumnElement[str], test: TextTest) -> ColumnElement[bool]:
    if isinstance(test, Contains):
        return contains(expr, test.text)
    return expr.in_(test.values) if isinstance(test, OneOf) else compared(expr, test)


def contains(expr: ColumnElement[str], text: str) -> ColumnElement[bool]:
    return func.lower(expr).like(f"%{like_literal(text.lower())}%", escape="\\")


def like_literal(text: str) -> str:
    """``text`` matched literally inside a LIKE pattern escaped with a backslash."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
