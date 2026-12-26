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
import time
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from sqlalchemy import (
    ARRAY,
    ColumnElement,
    Connection,
    Engine,
    ExceptionContext,
    Select,
    TableClause,
    Update,
    any_,
    create_engine,
    event,
    func,
    literal,
    select,
    type_coerce,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import URL, make_url
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import DataError, OperationalError
from sqlalchemy.pool import ConnectionPoolEntry
from sqlalchemy.sql.base import ReadOnlyColumnCollection
from sqlalchemy.sql.dml import Insert
from sqlalchemy.sql.elements import ColumnClause

from visiofirm.core.addresses import shown
from visiofirm.core.database_errors import server_state, sqlite_code
from visiofirm.core.fields import instant_or_none
from visiofirm.errors import (
    AlreadyStored,
    Conflict,
    DatabaseBusy,
    LimitExceeded,
    NumberTooLarge,
    ValidationFailed,
    VisioFirmError,
)

logger = logging.getLogger(__name__)

# How many connections one process opens at most.
CONNECTIONS = 30
# How long a write waits for another's to end.
BUSY_TIMEOUT_MS = 10_000
# What a statement raises while the database is locked, or away for a moment: the same may do later.
NOT_NOW = (Conflict, DatabaseBusy, OperationalError)
_LOOKS_AGAIN_AFTER = 0.05  # SQLite's longest pause in the first quarter of a second that a write waits

T = TypeVar("T", int, str)
# Any table: SQLAlchemy's own ``Table`` stands for one whose columns are ``Any``.
StoredTable = TableClause[ReadOnlyColumnCollection[str, ColumnClause[object]]]

_lock = threading.Lock()
_current: tuple[str, Engine] | None = None  # the engine, and the URL it is for


def _use_wal(cursor: sqlite3.Cursor) -> None:
    """Switch the file to WAL, which it then stays in. SQLite's own waiting leaves out this one statement."""
    until = time.monotonic() + BUSY_TIMEOUT_MS / 1000
    while True:
        try:
            cursor.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY or time.monotonic() > until:
                raise
        time.sleep(0.01)  # another server is opening the new file too


def _configure_sqlite(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_connection: sqlite3.Connection, _record: ConnectionPoolEntry) -> None:
        cursor = dbapi_connection.cursor()
        try:
            _use_wal(cursor)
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
    def _utc(dbapi_connection: DBAPIConnection, _record: ConnectionPoolEntry) -> None:
        # A day, as ``date()`` counts them, starts at midnight UTC as on SQLite,
        # whatever time zone the server is set to.
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SET TIME ZONE 'UTC'")
        finally:
            cursor.close()
        dbapi_connection.commit()


def _configure_errors(engine: Engine) -> None:
    @event.listens_for(engine, "handle_error")
    def _answer(context: ExceptionContext) -> VisioFirmError | None:
        """Giving way to another writer, or a value that cannot be stored, is no fault of the server.

        Any other ``DataError``, such as a bad cast, is a fault in our own SQL and stays one.
        """
        error = context.original_exception
        state, code = server_state(error), sqlite_code(error)
        if code & 0xFF == sqlite3.SQLITE_BUSY:
            return DatabaseBusy("The database is busy with another change. Try again in a moment")
        if state == "23505" or code in (
            sqlite3.SQLITE_CONSTRAINT_UNIQUE,
            sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY,
        ):
            return AlreadyStored(
                "Someone else stored the same at this moment, so nothing was stored: try again"
            )
        # A deadlock or a serialization failure.
        if state in ("40P01", "40001"):
            return Conflict("Someone else was changing the same data, so nothing was stored: try again")
        # SQLite's module refuses the number itself, with an error of Python's.
        if state == "22003" or isinstance(error, OverflowError):
            return NumberTooLarge("One of the numbers is outside the range that the database can store")
        if isinstance(context.sqlalchemy_exception, DataError):
            if state is None and "NUL" in str(error):  # psycopg refuses it before the server sees it
                return ValidationFailed("The database cannot store NUL characters: remove them from the text")
            if state == "22001":  # SQLite keeps it: what people send is measured before it comes here
                return LimitExceeded("One of the texts is longer than the database can keep")
            if state == "22021":
                return ValidationFailed(
                    "The text contains a character that the database's encoding does not have"
                )
        return None


def create(url: str) -> Engine:
    """Build an engine for one database URL."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        if parsed.database:
            Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
        # FastAPI runs blocking handlers in a thread pool, so connections are
        # created on one thread and used on another.
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False},
            pool_size=10,
            max_overflow=CONNECTIONS - 10,
        )
        _configure_sqlite(engine)
    elif parsed.get_backend_name() == "postgresql":
        # pool_pre_ping survives a database restart or an idle connection
        # reaped by a proxy, which is the common failure in a container setup.
        engine = create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=CONNECTIONS - 10)
        _configure_postgresql(engine)
    else:
        raise ValidationFailed("Unsupported database backend", dialect=parsed.get_backend_name())
    _configure_errors(engine)
    return engine


def address() -> URL:
    """Where the database is, by the settings; it is not opened."""
    from visiofirm.config import get_settings

    return make_url(get_settings().database_url)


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
            logger.debug("Database engine for %s", shown(url))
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


@dataclass(frozen=True, slots=True)
class _Lease:
    ask: Callable[[], None]
    left: Callable[[], float]


_lease: ContextVar[_Lease | None] = ContextVar("visiofirm_lease", default=None)


@contextmanager
def only_while_held(ask: Callable[[], None], *, left: Callable[[], float]) -> Iterator[None]:
    """What the block stores is stored only while its right to do so is its own.

    ``ask`` is called before each transaction: it takes the right for some time, or raises, and then nothing
    is begun. It may wait for an answer, as nothing is locked yet. ``left`` is called before each commit, and
    must not wait: the seconds for which the right is still good, or it raises, and then nothing of that transaction is
    stored.
    """
    token = _lease.set(_Lease(ask, left))
    try:
        yield
    finally:
        _lease.reset(token)


def _ask_first() -> None:
    lease = _lease.get()
    if lease is not None:
        lease.ask()


def _check_lease(conn: Connection) -> None:
    lease = _lease.get()
    if lease is None:
        return
    left = lease.left()
    if not is_sqlite(conn):  # a process that falls asleep before its commit comes too late with it
        waits = str(max(1, int(left * 1000)))
        conn.execute(select(func.set_config("idle_in_transaction_session_timeout", waits, True)))


@contextmanager
def transaction() -> Iterator[Connection]:
    """A connection wrapped in one atomic transaction; inside :func:`atomic`, a savepoint of it."""
    unit = _unit.get()
    if unit is not None:
        with unit.conn.begin_nested():
            yield unit.conn
        return
    _ask_first()
    with get_engine().begin() as conn:
        yield conn
        _check_lease(conn)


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
    _ask_first()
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
        _check_lease(conn)
    for action in unit.after_commit:
        _attempt(action)


def let_others_write() -> None:
    """Between two transactions of a long piece of work, for as long as it takes others to get their turn.

    PostgreSQL has them wait for the same rows only. SQLite has one writer at a time and no queue: who
    waits looks again up to :data:`_LOOKS_AGAIN_AFTER` seconds later, and a writer that begins at once
    would nearly always be there before. Who has waited for longer than that quarter of a second looks half as
    often: keep the transactions shorter.
    """
    if _unit.get() is None and get_engine().dialect.name == "sqlite":
        time.sleep(_LOOKS_AGAIN_AFTER)


@contextmanager
def at_one_moment() -> Iterator[None]:
    """What the block reads is the database as it was at its first read; it writes nothing.

    Inside :func:`atomic` it reads as that block does: what others stored in between shows
    on PostgreSQL, unless a lock keeps them waiting.
    """
    if _unit.get() is not None:
        yield
        return
    with get_engine().connect() as conn:
        if not is_sqlite(conn):
            conn = conn.execution_options(isolation_level="REPEATABLE READ")
        with conn.begin():
            if is_sqlite(conn):
                conn.exec_driver_sql("BEGIN")  # the driver would begin at a write
            token = _unit.set(_Unit(conn))
            try:
                yield
            finally:
                _unit.reset(token)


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
    except Exception:  # whatever it is, it is too late to refuse
        logger.exception("%r failed after its commit", action)


def lock_rows(conn: Connection, key: ColumnElement[T], values: Collection[T]) -> None:
    """Take the rows with these keys, in the keys' order, until the transaction ends.

    Two writers that each change several of the same rows could otherwise hold
    one apiece and wait for the other's. SQLite has one writer at a time.
    """
    wanted = set(values)
    if wanted:
        lock_selected(conn, select(key).where(among(key, wanted)).order_by(key))


def lock_selected(conn: Connection, rows: Select[T]) -> None:
    """The same for the rows of a query, which gives them in the order of their keys."""
    if not is_sqlite(conn):
        locked(conn, rows)


def locked(conn: Connection, rows: Select[T]) -> list[T]:
    """The same, and the keys of those that are still there."""
    held = rows if is_sqlite(conn) else rows.with_for_update(key_share=True)
    return list(conn.execute(held).scalars())


def among(column: ColumnElement[T], values: Collection[T]) -> ColumnElement[bool]:
    """``column IN values`` for any number of them.

    Each member of an ``IN`` is a parameter of its own, and a driver takes some
    tens of thousands at most: fewer than a large project has images. A long
    list goes as one parameter, a JSON array or a PostgreSQL one.
    """
    if len(values) <= 500:
        return column.in_(values)
    return in_list(
        column,
        literal(as_list(values), None if get_engine().dialect.name == "sqlite" else ARRAY(column.type)),
    )


def in_list(column: ColumnElement[T], values: ColumnElement[object]) -> ColumnElement[bool]:
    """``column`` is one of a list that is a single parameter, as :func:`as_list` makes it."""
    if get_engine().dialect.name == "sqlite":
        return column.in_(select(func.json_each(values).table_valued("value").c.value))
    return column == any_(type_coerce(values, ARRAY(column.type)))


def as_list(values: Collection[T]) -> str | list[T]:
    """A list as one parameter: JSON for SQLite, an array for PostgreSQL."""
    return json.dumps(list(values)) if get_engine().dialect.name == "sqlite" else list(values)


def count_rows(conn: Connection, table: StoredTable, *conditions: ColumnElement[bool]) -> int:
    return conn.execute(select(func.count()).select_from(table).where(*conditions)).scalar_one()


def is_sqlite(conn: Connection) -> bool:
    return conn.dialect.name == "sqlite"


def insert_ignore(conn: Connection, table: StoredTable) -> Insert:
    """An INSERT that skips rows violating a unique constraint.

    ``INSERT OR IGNORE`` and ``ON CONFLICT DO NOTHING`` mean the same thing but
    are spelled per dialect, and SQLAlchemy only exposes the clause on the
    dialect-specific insert construct.
    """
    if is_sqlite(conn):
        return sqlite.insert(table).on_conflict_do_nothing()
    return postgresql.insert(table).on_conflict_do_nothing()
