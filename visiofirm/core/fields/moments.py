"""Dates and date-times, written as ISO 8601 text and compared as moments."""

from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta, tzinfo

# What PostgreSQL takes in a timestamp; no place on Earth is past 14.
MAX_OFFSET = timedelta(hours=16)
# The ISO 8601 spellings SQLite and PostgreSQL read as Python does; no zone means UTC.
DATE_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})?)?", re.ASCII
)


def moment_of(value: str, *, end: bool = False, tz: tzinfo = UTC) -> datetime:
    """An ISO date or date-time in UTC; ``ValueError`` when it is not one.

    Without a zone it is of ``tz``. A bare date is its first moment, or with ``end`` its last.
    """
    text = value.strip()
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if end and len(text) == 10:
        moment = datetime.combine(moment, time.max)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    try:
        return moment.astimezone(UTC)
    except OverflowError as exc:  # past year 1 or 9999 once in UTC
        raise ValueError(str(exc)) from None


def instant(value: str, *, end: bool = False) -> float:
    """:func:`moment_of` ``value`` as seconds since 1970."""
    return moment_of(value, end=end).timestamp()


def instant_or_none(value: object) -> float | None:
    """:func:`instant` of what may not be a date at all."""
    try:
        return instant(value) if isinstance(value, str) else None
    except ValueError:
        return None
