"""Who removes a project has it to themselves: its name, and so what they delete, may be another project's after."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError

from visiofirm.config import get_settings
from visiofirm.core.locks import hold
from visiofirm.db.engine import get_engine

_REMOVAL = 1_448_300_106  # the first of two numbers; any that nothing else locks with


@contextmanager
def held_for_removal(project_id: int) -> Iterator[bool]:
    """Whether nobody else is removing this project; if so, nobody else can until the block ends.

    Nobody waits, and nobody who only works on the project is kept from it. What the block writes is stored as it
    goes. All servers see it: they share the PostgreSQL, or with SQLite the disk.
    """
    in_use = _on_disk if get_engine().dialect.name == "sqlite" else _in_database
    with in_use(project_id) as free:
        yield free


@contextmanager
def _on_disk(project_id: int) -> Iterator[bool]:
    folder = get_settings().tmp_dir / "deleting"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / str(project_id)).open("wb") as lock:
        free = hold(lock)
        yield free
        if free:
            with suppress(OSError):  # Windows keeps a file that is open
                Path(lock.name).unlink()


@contextmanager
def _in_database(project_id: int) -> Iterator[bool]:
    conn = get_engine().connect()  # of its own: the block commits meanwhile
    try:
        conn.execute(select(func.set_config("idle_in_transaction_session_timeout", "0", True)))
        yield conn.execute(select(func.pg_try_advisory_xact_lock(_REMOVAL, project_id))).scalar_one()
    finally:
        with suppress(DBAPIError):  # the network may have cut it off: what was to be done is done
            conn.close()
