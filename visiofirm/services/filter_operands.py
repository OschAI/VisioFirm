"""The values a person's filter compares with, checked and turned into the tests of :mod:`visiofirm.db.filters`."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, tzinfo
from math import isfinite, nan

from pydantic import JsonValue

from visiofirm.core.days import day_start
from visiofirm.core.fields import moment_of
from visiofirm.db.filters.comparisons import (
    Between,
    Compare,
    Comparison,
    Contains,
    MomentTest,
    NumberTest,
    OneOf,
    TextTest,
    Within,
)
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.filters import FilterRule


# --------------------------------------------------------------- single values
def as_list(value: JsonValue, *, key: str) -> list[JsonValue]:
    if value is None:
        raise ValidationFailed("The rule needs a value", key=key)
    return value if isinstance(value, list) else [value]


def as_text(value: JsonValue, *, key: str) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    raise ValidationFailed("The rule needs a text value", key=key)


def as_texts(value: JsonValue, *, key: str) -> tuple[str, ...]:
    return tuple(as_text(each, key=key) for each in as_list(value, key=key))


def as_number(value: JsonValue, *, key: str) -> float:
    """A finite one: no comparison with "nan" or infinity means anything, and SQLite reads "nan" as NULL."""
    try:
        number = (
            float(value)
            if isinstance(value, (int, float)) and not isinstance(value, bool)
            else float(str(value))
        )
    except (ValueError, OverflowError):
        number = nan
    if not isfinite(number):
        raise ValidationFailed("The rule needs a number", key=key, value=str(value)[:80])
    return number


def as_bool(value: JsonValue, *, key: str) -> bool:
    """A rule that leaves its value out means yes."""
    if value is None:
        return True
    if isinstance(value, (bool, int, float)):
        return bool(value)
    lowered = str(value).strip().lower()
    if lowered in ("true", "1", "yes", "on"):
        return True
    if lowered in ("false", "0", "no", "off"):
        return False
    raise ValidationFailed("The rule needs true or false", key=key, value=value)


def as_moment(value: JsonValue, tz: tzinfo = UTC, *, end: bool = False) -> datetime:
    """A rule's date or date-time of ``tz``, in UTC; a bare date starts, or with ``end`` ends, its day."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationFailed("A date is YYYY-MM-DD or ISO datetime", value=value)
    try:
        if tz is UTC or len(value.strip()) != 10:
            return moment_of(value, end=end, tz=tz)
        day = date.fromisoformat(value.strip())
    except ValueError:
        raise ValidationFailed("A date is YYYY-MM-DD or ISO datetime", value=value) from None
    try:
        return (
            day_start(day + timedelta(days=1), tz) - timedelta(microseconds=1) if end else day_start(day, tz)
        )
    except OverflowError:  # the first or the last day there is
        return (datetime.max if end else datetime.min).replace(tzinfo=UTC)


def _instant(value: JsonValue, *, end: bool = False) -> float:
    """The same as seconds since 1970."""
    return as_moment(value, end=end).timestamp()


# ----------------------------------------------------------------------- tests
# Each is given an operator that visiofirm.services.filter_operators lets the key have, and never one that denies.
def comparison_of(rule: FilterRule) -> Comparison:
    match rule.op:
        case "eq" | "gte" | "gt" | "lte" | "lt":
            return rule.op
    raise AssertionError(f"{rule.op} compares with no single value")


def number_test(rule: FilterRule) -> NumberTest:
    match rule.op:
        case "in":
            return OneOf(tuple(as_number(each, key=rule.key) for each in as_list(rule.value, key=rule.key)))
        case "between":
            low, high = (as_number(bound, key=rule.key) for bound in _number_bounds(rule))
            return Between(min(low, high), max(low, high))
    return Compare(comparison_of(rule), as_number(rule.value, key=rule.key))


def _number_bounds(rule: FilterRule) -> tuple[JsonValue, JsonValue]:
    value = rule.value
    if isinstance(value, list) and len(value) == 2:
        return value[0], value[1]
    if isinstance(value, dict):
        return value.get("from", value.get("min")), value.get("to", value.get("max"))
    raise ValidationFailed("between takes [low, high]", key=rule.key)


def moment_test(rule: FilterRule) -> MomentTest:
    """Moments compare whatever zone each was written in. A bare date in the rule is its whole day (UTC)."""
    match rule.op:
        case "between":
            bounds = as_list(rule.value, key=rule.key)
            if isinstance(rule.value, dict):
                bounds = [rule.value.get("from"), rule.value.get("to")]
            if len(bounds) != 2:
                raise ValidationFailed("between takes [from, to]", key=rule.key)
            low, high = sorted(bounds, key=_instant)
            return _span(low, high)
        case "eq" | "in":
            return Within(tuple(_span(each, each) for each in as_list(rule.value, key=rule.key)))
    # After a day is after its end; up to a day includes it.
    return Compare(comparison_of(rule), _instant(rule.value, end=rule.op in ("gt", "lte")))


def _span(first: JsonValue, last: JsonValue) -> Between[float]:
    return Between(_instant(first), _instant(last, end=True))


def text_test(rule: FilterRule) -> TextTest:
    match rule.op:
        case "in":
            return OneOf(as_texts(rule.value, key=rule.key))
        case "contains":
            return Contains(as_text(rule.value, key=rule.key))
        case "between":
            values = as_list(rule.value, key=rule.key)
            if len(values) != 2:
                raise ValidationFailed("between takes [low, high]", key=rule.key)
            low, high = sorted(as_text(each, key=rule.key) for each in values)
            return Between(low, high)
    return Compare(comparison_of(rule), as_text(rule.value, key=rule.key))
