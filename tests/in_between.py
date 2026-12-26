"""Another thread's write, started in the middle of this one's."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import TypeVar

from sqlalchemy import Connection, event

from visiofirm.db.engine import get_engine
from visiofirm.errors import VisioFirmError

R = TypeVar("R")
S = TypeVar("S")
Write = Callable[[], object]


def between(first: Callable[[], R], read: str, second: Callable[[], S], *, nth: int = 1) -> tuple[R, S]:
    """What both give when ``second`` starts right after ``first`` ran its ``nth`` statement with ``read`` in it.

    ``second`` has a second to get through before ``first`` goes on: it does where nothing keeps it waiting.
    Neither is given a transaction here, which would do that on SQLite whatever the code does.
    """
    engine, thread = get_engine(), threading.get_ident()
    started: list[Future[S]] = []
    seen = 0

    def start(_conn: Connection, _cursor: object, statement: str, *_rest: object) -> None:
        nonlocal seen
        if threading.get_ident() != thread or read not in " ".join(statement.split()):
            return
        seen += 1
        if seen == nth:
            started.append(other.submit(second))
            wait(started, timeout=1)

    with ThreadPoolExecutor(1) as other:
        event.listen(engine, "after_cursor_execute", start)
        try:
            done = first()
        finally:
            event.remove(engine, "after_cursor_execute", start)
        assert started, f"the first never ran {read!r}"
        return done, started[0].result(timeout=30)


def tried(write: Write) -> Callable[[], object]:
    """What it gives, or how it is refused."""

    def run() -> object:
        try:
            return write()
        except VisioFirmError as refused:
            return refused

    return run


def race(first: Write, second: Write) -> list[object]:
    """What both give when they start at the same moment."""
    ready = threading.Barrier(2)

    def go(write: Write) -> object:
        ready.wait(timeout=10)
        return tried(write)()

    with ThreadPoolExecutor(2) as pool:
        return [f.result(timeout=60) for f in [pool.submit(go, first), pool.submit(go, second)]]


def refusals(results: list[object]) -> list[VisioFirmError]:
    return [result for result in results if isinstance(result, VisioFirmError)]
