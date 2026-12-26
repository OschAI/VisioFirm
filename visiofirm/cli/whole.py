"""Leaving nothing half done, whatever ends a command: Ctrl-C, ``kill``, a closed terminal, a full disk."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import IO, NoReturn

from visiofirm.core.locks import hold
from visiofirm.errors import VisioFirmError

ENDING = (signal.SIGTERM,) if sys.platform == "win32" else (signal.SIGTERM, signal.SIGHUP)


class Ended(KeyboardInterrupt):
    """``kill`` or a closed terminal ends the command, which is cleaned up after like Ctrl-C."""

    def __init__(self, number: int) -> None:
        super().__init__()
        self.number = number


def _end(number: int, _frame: FrameType | None) -> NoReturn:
    raise Ended(number)


@contextmanager
def ending_like_ctrl_c() -> Iterator[None]:
    """In here ``kill`` and a closed terminal raise :class:`Ended`, unless they are ignored, as with nohup."""
    if threading.current_thread() is not threading.main_thread():
        yield  # signals reach the main thread only
        return
    before = {number: signal.getsignal(number) for number in ENDING}
    for number, handler in before.items():
        if handler is signal.SIG_DFL:
            signal.signal(number, _end)
    try:
        yield
    finally:
        for number, handler in before.items():
            if handler is signal.SIG_DFL:
                signal.signal(number, handler)


@contextmanager
def to_the_end() -> Iterator[None]:
    """Ctrl-C and the like end the command after this, not in the middle of it."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    came: list[int] = []
    before = {number: signal.getsignal(number) for number in (signal.SIGINT, *ENDING)}
    for number, handler in before.items():
        if handler is not signal.SIG_IGN:
            signal.signal(number, lambda number, _: came.append(number))
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    if came:
        signal.raise_signal(came[0])


@contextmanager
def written_whole(target: Path) -> Iterator[Path]:
    """Where to write a file, readable by you only: it takes the place of ``target`` once it is complete."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f".{target.name}.{os.getpid()}.partial")
    try:
        os.close(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
        yield partial
        with partial.open("r+b") as written:  # Windows syncs no file that is open for reading only
            os.fsync(written.fileno())  # on the disk before the old one goes, should the power fail
        partial.replace(target)
    except OSError as exc:
        if exc.filename in (partial, str(partial)):  # a name that nobody gave
            exc.filename = str(target)
        raise
    finally:
        partial.unlink(missing_ok=True)


@contextmanager
def locked(path: Path, busy: str, *, wait: float = 0) -> Iterator[None]:
    """One process at a time in here; another is refused with ``busy`` after so many seconds."""
    until = time.monotonic() + wait
    with path.open("ab") as lock:
        while not _hold(lock):
            if time.monotonic() >= until:
                raise VisioFirmError(busy, folder=str(path.parent))
            time.sleep(0.05)
        yield


def _hold(lock: IO[bytes]) -> bool:
    try:
        return hold(lock)
    except OSError:  # this file system knows no locks
        return True
