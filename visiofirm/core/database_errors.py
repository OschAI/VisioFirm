"""What a database's own error says of its cause: SQLite's code, PostgreSQL's state. No driver is needed for it."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class _SqliteError(Protocol):
    """An error that SQLite itself reported; one of Python's module has no code."""

    sqlite_errorcode: int


@runtime_checkable
class _ServerError(Protocol):
    """An error of the PostgreSQL driver, which an install on SQLite does not have."""

    sqlstate: str | None


def sqlite_code(error: BaseException) -> int:
    """SQLite's extended code; its lowest byte is the primary one. 0 for any other error."""
    return error.sqlite_errorcode if isinstance(error, _SqliteError) else 0


def server_state(error: BaseException) -> str | None:
    """The five characters by which PostgreSQL names the error; None for any other."""
    return error.sqlstate if isinstance(error, _ServerError) else None
