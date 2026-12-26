"""What every table shares: the one ``metadata``, the clock and the timestamp column."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Self

from sqlalchemy import DateTime, Dialect, MetaData
from sqlalchemy.sql.operators import OperatorType
from sqlalchemy.types import TypeDecorator, TypeEngine

# Explicit names let Alembic emit ALTER statements for constraints on every
# dialect; without them SQLite produces unnamed constraints Alembic cannot
# address later.
metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s",
        "pk": "pk_%(table_name)s",
    }
)


class _UtcMoment(TypeDecorator[datetime]):
    """A moment, in UTC and with its zone on both databases: SQLite stores none, and would hand it back without."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return _in_utc(value)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return _in_utc(value)

    def coerce_compared_value(self, op: OperatorType | None, value: object) -> Self | TypeEngine[timedelta]:
        """What is added to a moment is a time span, and no moment itself."""
        return self if isinstance(value, datetime) else self.impl_instance.coerce_compared_value(op, value)


def _in_utc(value: datetime | None) -> datetime | None:
    """One without a zone is taken for UTC."""
    if value is None:
        return None
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


Timestamp = _UtcMoment()


def _now() -> datetime:
    """Timestamps are generated in Python so both dialects agree on UTC."""
    return datetime.now(UTC)
