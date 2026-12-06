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

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, create_engine, event
from sqlalchemy.engine import make_url

logger = logging.getLogger(__name__)

_engine: Engine | None = None
_engine_url: str | None = None


def _configure_sqlite(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_connection, _record) -> None:  # noqa: ANN001 - DBAPI handle
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode = WAL")
            cursor.execute("PRAGMA synchronous = NORMAL")
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.execute("PRAGMA busy_timeout = 10000")
        finally:
            cursor.close()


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
    return engine


def get_engine() -> Engine:
    """The process-wide engine, rebuilt if the configured URL changes."""
    global _engine, _engine_url
    from visiofirm.config import get_settings

    url = get_settings().database_url
    if _engine is None or _engine_url != url:
        if _engine is not None:
            _engine.dispose()
        _engine = create(url)
        _engine_url = url
        logger.debug("Database engine for %s", make_url(url).render_as_string(hide_password=True))
    return _engine


def dispose() -> None:
    """Close pooled connections; used by tests and at shutdown."""
    global _engine, _engine_url
    if _engine is not None:
        _engine.dispose()
    _engine, _engine_url = None, None


@contextmanager
def connection() -> Iterator[Connection]:
    """A connection for reads, returned to the pool on exit."""
    with get_engine().connect() as conn:
        yield conn


@contextmanager
def transaction() -> Iterator[Connection]:
    """A connection wrapped in one atomic transaction."""
    with get_engine().begin() as conn:
        yield conn


def is_sqlite(conn: Connection) -> bool:
    return conn.dialect.name == "sqlite"
