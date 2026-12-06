"""Raw SQLite access, kept for reading a pre-1.4 install.

The application itself goes through :mod:`visiofirm.db.engine` now. These two
helpers remain because the importer has to open old project files directly,
before their contents exist in the configured database.

Original notes follow.


This replaces 70 ad-hoc ``sqlite3.connect`` call sites.  The pragmas are the
point of centralising it:

* ``journal_mode=WAL`` lets the annotation UI read while a pre-annotation job
  writes, instead of the two blocking each other.
* ``foreign_keys=ON`` was never set, so every ``REFERENCES`` clause in the old
  schema was decorative and orphan rows accumulated freely.
* ``busy_timeout`` turns "database is locked" crashes into a short wait.

The old code also used ``with sqlite3.connect(...)`` as if it closed the
handle.  It does not -- it only ends the transaction -- which is why project
deletion needed a twenty-attempt retry loop to beat lingering file locks.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_PRAGMAS = (
    "PRAGMA journal_mode = WAL",
    "PRAGMA synchronous = NORMAL",
    "PRAGMA foreign_keys = ON",
    "PRAGMA busy_timeout = 10000",
)


@contextmanager
def connect(path: str | Path) -> Iterator[sqlite3.Connection]:
    """Open a configured connection and guarantee it is closed."""
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        for pragma in _PRAGMAS:
            conn.execute(pragma)
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(path: str | Path) -> Iterator[sqlite3.Connection]:
    """Open a connection wrapped in a single atomic transaction."""
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
