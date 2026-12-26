"""Rows grouped by calendar day in a person's time zone, alike on SQLite and PostgreSQL."""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo

from sqlalchemy import ColumnElement, DateTime, Interval, case, cast, func, literal

from visiofirm.db.engine import get_engine


def _offset(moment: datetime, tz: tzinfo) -> timedelta:
    return moment.astimezone(tz).utcoffset() or timedelta()


def _clock_changes(start: datetime, end: datetime, tz: tzinfo) -> list[tuple[datetime, timedelta]]:
    """Where the offset from UTC changes between two moments: each change and the offset before it."""
    changes = []
    while start < end:
        following = min(start + timedelta(days=1), end)
        before = _offset(start, tz)
        if _offset(following, tz) != before:
            low, high = start, following
            while high - low > timedelta(seconds=1):
                middle = low + (high - low) / 2
                low, high = (middle, high) if _offset(middle, tz) == before else (low, middle)
            changes.append((high.replace(microsecond=0), before))
        start = following
    return changes


def _shifted_day(column: ColumnElement[datetime], offset: timedelta) -> ColumnElement[str]:
    """The date of a UTC column once moved by ``offset``."""
    if get_engine().dialect.name == "sqlite":
        return func.date(column, f"{int(offset.total_seconds()):+d} seconds")
    return func.date(func.timezone("UTC", cast(column, DateTime(timezone=True))) + literal(offset, Interval))


def local_day(
    column: ColumnElement[datetime], start: datetime, end: datetime, tz: tzinfo
) -> ColumnElement[str]:
    """The day in ``tz`` of a UTC column whose values lie between ``start`` and ``end``, to group by."""
    last = _shifted_day(column, _offset(end, tz))
    changes = [
        (column < moment, _shifted_day(column, offset)) for moment, offset in _clock_changes(start, end, tz)
    ]
    return case(*changes, else_=last) if changes else last
