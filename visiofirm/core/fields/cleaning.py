"""One value, checked and normalised against its field."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import JsonValue

from visiofirm.core.fields.kinds import AttributeType
from visiofirm.core.fields.moments import DATE_TIME, MAX_OFFSET, instant
from visiofirm.core.fields.readable import json_fault

if TYPE_CHECKING:
    from visiofirm.core.fields.definitions import AttributeDef

MAX_TEXT = 20_000


def clean_value(defn: AttributeDef, value: JsonValue) -> JsonValue:
    """Validate and normalise one value against its field; raise ``ValueError``."""
    return _CLEANERS[defn.type](defn, value)


def _bool(defn: AttributeDef, value: JsonValue) -> bool:
    if not isinstance(value, bool):
        raise ValueError("must be true or false")
    return value


def _number(defn: AttributeDef, value: JsonValue) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("must be a number")
    try:
        number = float(value)
    except OverflowError:  # a whole number of hundreds of digits
        number = math.inf
    if not math.isfinite(number):
        raise ValueError("must be a finite number")
    if defn.min is not None and number < defn.min:
        raise ValueError(f"must be at least {defn.min:g}")
    if defn.max is not None and number > defn.max:
        raise ValueError(f"must be at most {defn.max:g}")
    return value


def _whole(value: JsonValue) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("must be a number")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("must be a whole number")
    return int(value)


def _count(defn: AttributeDef, value: JsonValue) -> int | float:
    count = _whole(value)
    if count < 0:
        raise ValueError("must be 0 or more")
    return _number(defn, count)


def _rating(defn: AttributeDef, value: JsonValue) -> int | float:
    rating = _whole(value)
    low = 1 if defn.min is None else defn.min
    high = 5 if defn.max is None else defn.max
    if not low <= rating <= high:
        raise ValueError(f"must be between {low:g} and {high:g}")
    return _number(defn, rating)


def _text(defn: AttributeDef, value: JsonValue) -> str:
    _refuse_unreadable(value)
    if not isinstance(value, str):
        raise ValueError("must be text")
    if len(value) > MAX_TEXT:
        raise ValueError(f"must be at most {MAX_TEXT} characters")
    if defn.pattern is not None and re.fullmatch(defn.pattern, value) is None:
        raise ValueError(f"must match {defn.pattern}")
    return value


def _date(defn: AttributeDef, value: JsonValue) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("must be a date as YYYY-MM-DD")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"not a valid date: {exc}") from None
    return value


def _datetime(defn: AttributeDef, value: JsonValue) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("must be a date-time as ISO 8601")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        instant(value)
    except ValueError as exc:
        raise ValueError(f"not a valid date-time: {exc}") from None
    if abs(parsed.utcoffset() or timedelta()) >= MAX_OFFSET:
        raise ValueError("not a valid date-time: its offset from UTC must be under 16 hours")
    # Kept as written when every database can read it, else respelled.
    return value if DATE_TIME.fullmatch(value) else parsed.isoformat()


def _choice(defn: AttributeDef, value: JsonValue) -> str:
    _refuse_unreadable(value)
    if not isinstance(value, str) or value not in defn.options:
        raise ValueError(f"must be one of {', '.join(defn.options)}")
    return value


def _choices(defn: AttributeDef, value: JsonValue) -> JsonValue:
    _refuse_unreadable(value)
    if not isinstance(value, (list, tuple)):
        raise ValueError("must be a list of choices")
    chosen = [item for item in value if isinstance(item, str)]
    if len(chosen) != len(value):
        raise ValueError("must be a list of choices")
    unknown = [item for item in chosen if item not in defn.options]
    if unknown:
        raise ValueError(f"unknown choice(s): {', '.join(unknown)}")
    return [*dict.fromkeys(chosen)]


def _refuse_unreadable(value: JsonValue) -> None:
    if fault := json_fault(value):
        raise ValueError(fault)


_CLEANERS: dict[AttributeType, Callable[[AttributeDef, JsonValue], JsonValue]] = {
    "bool": _bool,
    "boolean": _bool,
    "number": _number,
    "count": _count,
    "rating": _rating,
    "text": _text,
    "date": _date,
    "datetime": _datetime,
    "select": _choice,
    "choice": _choice,
    "multi": _choices,
}
