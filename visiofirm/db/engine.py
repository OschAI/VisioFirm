"""One engine for the process, configured from a database URL.

``VISIOFIRM_DATABASE_URL`` selects the backend. Unset, it is a single SQLite
file in the cache directory, which is what a laptop install uses and needs no
driver. A server points it at PostgreSQL:

    VISIOFIRM_DATABASE_URL=postgresql+psycopg://visiofirm:…@db/visiofirm

The pragmas below are the reason SQLite access is centralised here: WAL lets
the annotation UI read while a pre-annotation job writes, foreign keys were
never enforced before so orphan rows accumulated freely, and ``busy_timeout``
turns "database is locked" crashes into a short wait.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TypeVar

from sqlalchemy import (
    ARRAY,
    ColumnElement,
    Connection,
    Engine,
    ExceptionContext,
    Table,
    Update,
    any_,
    create_engine,
    event,
    func,
    literal,
    select,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DataError
from sqlalchemy.sql.dml import Insert

from visiofirm.errors import Conflict, DatabaseBusy, ValidationFailed, VisioFirmError
from visiofirm.fields import instant_or_none

logger = logging.getLogger(__name__)

# How long a write waits for another's to end.
BUSY_TIMEOUT_MS = 10_000

T = TypeVar("T", int, str)

_lock = threading.Lock()
_current: tuple[str, Engine] | None = None  # the engine, and the URL it is for


def _configure_sqlite(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_connection, _record) -> None:  # noqa: ANN001 - DBAPI handle
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode = WAL")
            cursor.execute("PRAGMA synchronous = NORMAL")
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        finally:
            cursor.close()
        # SQLite's own date functions miss some ISO 8601 spellings and round to
        # milliseconds; PostgreSQL has timestamps for this.
        dbapi_connection.create_function("vf_instant", 1, instant_or_none, deterministic=True)


def _configure_postgresql(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _utc(dbapi_connection, _record) -> None:  # noqa: ANN001 - DBAPI handle
        # A day, as ``date()`` counts them, starts at midnight UTC as on SQLite,
        # whatever time zone the server is set to.
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET TIME ZONE 'UTC'")
        dbapi_connection.commit()


def _configure_errors(engine: Engine) -> None:
    @event.listens_for(engine, "handle_error")
    def _answer(context: ExceptionContext) -> VisioFirmError | None:
        """Giving way to another writer, or a value that cannot be stored, is no fault of the server.

        Any other ``DataError``, such as a bad cast, is a fault in our own SQL and stays one.
        """
        error = context.original_exception
        state = getattr(error, "sqlstate", None)
        if getattr(error, "sqlite_errorcode", 0) & 0xFF == sqlite3.SQLITE_BUSY:
            return DatabaseBusy("The database is busy with another change. Try again in a moment")
        # A deadlock or a serialization failure.
        if state in ("40P01", "40001"):
            return Conflict("Someone else was changing the same data, so nothing was stored: try again")
        if isinstance(context.sqlalchemy_exception, DataError):
            if state is None and "NUL" in str(error):  # psycopg refuses it before the server sees it
                return ValidationFailed("The database cannot store NUL characters: remove them from the text")
            if state == "22021":
                return ValidationFailed(
                    "The text contains a character that the database's encoding does not have"
                )
            if state == "22003":
                return ValidationFailed("One of the numbers is outside the range that the database can store")
        return None


def create(url: str) -> Engine:
    """Build an engine for one database URL."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        if parsed.database:
            from pathlib import Path

            Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
        # FastAPI runs blocking handlers in a thread pool, so connections are
        # created on one thread and used on another.
        engine = create_engine(url, future=True, connect_args={"check_same_thread": False})
        _configure_sqlite(engine)
    else:
        # pool_pre_ping survives a database restart or an idle connection
        # reaped by a proxy, which is the common failure in a container setup.
        engine = create_engine(url, future=True, pool_pre_ping=True, pool_size=10, max_overflow=20)
        _configure_postgresql(engine)
    _configure_errors(engine)
    return engine


def get_engine() -> Engine:
    """The process-wide engine, rebuilt if the configured URL changes."""
    global _current
    from visiofirm.config import get_settings

    url = get_settings().database_url
    found = _current
    if found is not None and found[0] == url:
        return found[1]
    with _lock:  # the first requests come together, and share one
        if _current is None or _current[0] != url:
            if _current is not None:
                _current[1].dispose()
            _current = (url, create(url))
            logger.debug("Database engine for %s", make_url(url).render_as_string(hide_password=True))
        return _current[1]


def dispose() -> None:
    """Close pooled connections; used by tests and at shutdown."""
    global _current
    with _lock:
        if _current is not None:
            _current[1].dispose()
        _current = None


@dataclass(frozen=True, slots=True)
class _Unit:
    """The open :func:`atomic` block of this context."""

    conn: Connection
    after_commit: list[Callable[[], None]] = field(default_factory=list)


_unit: ContextVar[_Unit | None] = ContextVar("visiofirm_unit_of_work", default=None)


@contextmanager
def connection() -> Iterator[Connection]:
    """A connection for reads, returned to the pool on exit; inside :func:`atomic`, that block's own."""
    unit = _unit.get()
    if unit is not None:
        yield unit.conn
        return
    with get_engine().connect() as conn:
        yield conn


@contextmanager
def transaction() -> Iterator[Connection]:
    """A connection wrapped in one atomic transaction; inside :func:`atomic`, a savepoint of it."""
    unit = _unit.get()
    if unit is not None:
        with unit.conn.begin_nested():
            yield unit.conn
        return
    with get_engine().begin() as conn:
        yield conn


def write_if_free(statement: Update) -> None:
    """A write that can be left out, such as when something was last used: no request waits for it.

    SQLite has one writer at a time, and the next request writes the same again.
    """
    with get_engine().connect() as conn:
        if not is_sqlite(conn):
            conn.execute(statement)
            conn.commit()
            return
        conn.exec_driver_sql("PRAGMA busy_timeout = 0")
        try:
            conn.execute(statement)
            conn.commit()
        except DatabaseBusy:
            conn.rollback()
        finally:
            conn.exec_driver_sql(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")


@contextmanager
def atomic() -> Iterator[None]:
    """Everything this thread writes inside the block is stored together, or not at all.

    The services each open their own :func:`transaction`; a request that calls
    several of them wraps the calls in this one. What they read in between sees
    what they wrote. Nested blocks join the outer one.
    """
    if _unit.get() is not None:
        yield
        return
    with get_engine().connect() as conn, conn.begin():
        if is_sqlite(conn):
            # The driver would begin at the first write, after the reads: a
            # savepoint would then commit by itself, and another writer in
            # between would fail this one at once instead of making it wait.
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        unit = _Unit(conn)
        token = _unit.set(unit)
        try:
            yield
        finally:
            _unit.reset(token)
    for action in unit.after_commit:
        _attempt(action)


class _Rehearsed(Exception):
    """Ends a rehearsal, taking back what it stored."""


def rehearse(action: Callable[[], object]) -> None:
    """Run ``action`` and take back everything it stored, so it is refused here as it would be for real.

    For actions whose whole effect is in the database, or waits for the
    commit (events, removing files): a rehearsal never commits.
    """
    with suppress(_Rehearsed), atomic(), transaction():
        action()
        raise _Rehearsed


def after_commit(action: Callable[[], None]) -> None:
    """Run ``action`` once the enclosing :func:`atomic` block is stored (never if it fails), or now.

    One that fails is logged: what it follows is stored, and the caller is told so.
    """
    unit = _unit.get()
    if unit is None:
        _attempt(action)
    else:
        unit.after_commit.append(action)


def _attempt(action: Callable[[], None]) -> None:
    try:
        action()
    except Exception:  # noqa: BLE001 - whatever it is, it is too late to refuse
        logger.exception("%r failed after its commit", action)


def lock_rows(conn: Connection, key: ColumnElement[T], values: Collection[T]) -> None:
    """Take the rows with these keys, in the keys' order, until the transaction ends.

    Two writers that each change several of the same rows could otherwise hold
    one apiece and wait for the other's. SQLite has one writer at a time.
    """
    wanted = set(values)
    if wanted and not is_sqlite(conn):
        conn.execute(select(key).where(among(key, wanted)).order_by(key).with_for_update(key_share=True))


def among(column: ColumnElement[T], values: Collection[T]) -> ColumnElement[bool]:
    """``column IN values`` for any number of them.

    Each member of an ``IN`` is a parameter of its own, and a driver takes some
    tens of thousands at most: fewer than a large project has images. A long
    list goes as one parameter, a JSON array or a PostgreSQL one.
    """
    if len(values) <= 500:
        return column.in_(values)
    if get_engine().dialect.name == "sqlite":
        return column.in_(select(func.json_each(json.dumps(list(values))).table_valued("value").c.value))
    return column == any_(literal(list(values), ARRAY(column.type)))


def is_sqlite(conn: Connection) -> bool:
    return conn.dialect.name == "sqlite"


def insert_ignore(conn: Connection, table: Table) -> Insert:
    """An INSERT that skips rows violating a unique constraint.

    ``INSERT OR IGNORE`` and ``ON CONFLICT DO NOTHING`` mean the same thing but
    are spelled per dialect, and SQLAlchemy only exposes the clause on the
    dialect-specific insert construct.
    """
    name = conn.dialect.name
    if name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    elif name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:  # pragma: no cover - no third dialect is supported
        raise ValidationFailed("Unsupported database backend", dialect=name)
    return dialect_insert(table).on_conflict_do_nothing()
