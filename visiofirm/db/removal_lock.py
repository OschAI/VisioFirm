"""Who removes a project has it to themselves: its name, and so what they delete, may be another project's after."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError

from visiofirm.config import get_settings
from visiofirm.core.locks import hold
from visiofirm.db.engine import get_engine

# The first of two numbers; any that nothing else locks with.
_REMOVAL, _SIZES = 1_448_300_106, 1_448_300_107


@contextmanager
def held_for_removal(project_id: int) -> Iterator[bool]:
    """Whether nobody else is removing this project; if so, nobody else can until the block ends.

    Nobody waits, and nobody who only works on the project is kept from it. What the block writes is stored as it
    goes. All servers see it: they share the PostgreSQL, or with SQLite the disk.
    """
    with _held("deleting", _REMOVAL, project_id) as free:
        yield free


@contextmanager
def held_for_sizes() -> Iterator[bool]:
    """Whether no other process looks through the pictures of before; none does until the block ends."""
    with _held("sizes", _SIZES, 0) as free:
        yield free


@contextmanager
def _held(name: str, work: int, number: int) -> Iterator[bool]:
    on_disk = get_engine().dialect.name == "sqlite"
    with _on_disk(name, number) if on_disk else _in_database(work, number) as free:
        yield free


@contextmanager
def _on_disk(name: str, number: int) -> Iterator[bool]:
    folder = get_settings().tmp_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    place = folder / str(number)
    with place.open("wb") as lock:
        free = hold(lock)
        yield free
        if free and sys.platform != "win32":
            place.unlink(missing_ok=True)
    if sys.platform == "win32":  # which removes no file that somebody has open: the last one can
        with suppress(OSError):
            place.unlink()


@contextmanager
def _in_database(work: int, number: int) -> Iterator[bool]:
    conn = get_engine().connect()  # of its own: the block commits meanwhile
    try:
        conn.execute(select(func.set_config("idle_in_transaction_session_timeout", "0", True)))
        yield conn.execute(select(func.pg_try_advisory_xact_lock(work, number))).scalar_one()
    finally:
        with suppress(DBAPIError):  # the network may have cut it off: what was to be done is done
            conn.close()
