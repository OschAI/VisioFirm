"""One value of a JSON object stored as text, read by its key, as SQLite and PostgreSQL each spell it."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from sqlalchemy import (
    DateTime,
    Float,
    Integer,
    Interval,
    Text,
    and_,
    case,
    cast,
    exists,
    extract,
    func,
    literal,
    not_,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import ColumnElement

from visiofirm.db.engine import get_engine

# :data:`visiofirm.core.fields.DATE_TIME` for PostgreSQL, with every time of day and offset in range.
_OFFSET = r"[+-]([01][0-9]|2[0-3]):[0-5][0-9]"
_DATE_TIME_IN_RANGE = (
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}([T ]([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9](\.[0-9]{1,6})?)?"
    rf"(Z|{_OFFSET})?)?$"
)


class JsonValue(Protocol):
    """A value of any type. Read as one it does not have, it is NULL or the condition is false."""

    def present(self) -> ColumnElement[bool]:
        """There is one, and it is neither null nor an empty text or list."""

    def text(self) -> ColumnElement[str]: ...

    def number(self) -> ColumnElement[float]: ...

    def moment(self) -> ColumnElement[float]:
        """A date or date-time as seconds since 1970, as :func:`visiofirm.core.fields.instant` reads it.

        Anything else, such as what a field held before it became a date, is NULL.
        """

    def is_bool(self, wanted: bool) -> ColumnElement[bool]: ...

    def has(self, text: str) -> ColumnElement[bool]:
        """It is a list with this text in it."""


def json_value(column: ColumnElement[str | None], key: str) -> JsonValue:
    chosen = _OnPostgresql if get_engine().dialect.name == "postgresql" else _OnSqlite
    return chosen(column, key)


def _present(kind: ColumnElement[str], text: ColumnElement[str]) -> ColumnElement[bool]:
    return and_(kind.is_not(None), kind != "null", text.is_not(None), text != "", text != "[]")


class _OnSqlite:
    def __init__(self, column: ColumnElement[str | None], key: str) -> None:
        self._column = column
        self._path = f'$."{key}"'
        self._kind = func.json_type(column, self._path)
        self._value = func.json_extract(column, self._path)

    def present(self) -> ColumnElement[bool]:
        return _present(self._kind, self.text())

    def text(self) -> ColumnElement[str]:
        return cast(self._value, Text)

    def number(self) -> ColumnElement[float]:
        return cast(case((self._kind.in_(("integer", "real")), self._value), else_=None), Float)

    def moment(self) -> ColumnElement[float]:
        return func.vf_instant(self.text())  # registered by visiofirm.db.engine

    def is_bool(self, wanted: bool) -> ColumnElement[bool]:
        return and_(self._kind.in_(("true", "false")), self._value == (1 if wanted else 0))

    def has(self, text: str) -> ColumnElement[bool]:
        each = func.json_each(self._column, self._path).table_valued("value").alias("vf_item")
        return and_(
            self._kind == "array",
            exists(select(1).select_from(each).where(cast(each.c.value, Text) == text)),
        )


class _OnPostgresql:
    def __init__(self, column: ColumnElement[str | None], key: str) -> None:
        stored = cast(column, JSONB)
        self._value = stored.op("->")(key)
        self._text = stored.op("->>")(key)
        self._kind = func.jsonb_typeof(self._value)

    def present(self) -> ColumnElement[bool]:
        return _present(self._kind, self._text)

    def text(self) -> ColumnElement[str]:
        return self._text

    def number(self) -> ColumnElement[float]:
        return cast(case((self._kind == "number", self._text), else_=None), Float)

    def moment(self) -> ColumnElement[float]:
        # PostgreSQL fails the whole query on a value it cannot cast, so each is checked first: its
        # spelling, then that adding up its year, month and day comes back to the same date. An offset
        # is applied by hand: it may be under a day, where a timestamp takes less than 16 hours.
        text = cast(self._text, Text)
        year, month, day = (cast(func.substr(text, *part), Integer) for part in ((1, 4), (6, 2), (9, 2)))
        added_up = literal(datetime(2000, 1, 1)) + func.make_interval(year - 2000, month - 1, 0, day - 1)
        offset = case(
            (text.regexp_match(f"{_OFFSET}$"), extract("epoch", cast(func.right(text, 6), Interval))),
            else_=0,
        )
        local = extract("epoch", cast(func.regexp_replace(text, f"(Z|{_OFFSET})$", ""), DateTime()))
        return cast(
            case(
                (not_(text.regexp_match(_DATE_TIME_IN_RANGE)), None),
                (func.to_char(added_up, "YYYY-MM-DD") != func.substr(text, 1, 10), None),
                else_=local - offset,
            ),
            Float,
        )

    def is_bool(self, wanted: bool) -> ColumnElement[bool]:
        return and_(self._kind == "boolean", self._text == ("true" if wanted else "false"))

    def has(self, text: str) -> ColumnElement[bool]:
        return and_(self._kind == "array", func.jsonb_exists(self._value, text))
