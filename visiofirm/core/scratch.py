"""Disk space for work in progress: folders that go when their process has died, and a disk that is full."""

from __future__ import annotations

import errno
import logging
import sqlite3
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from types import TracebackType
from typing import Self

from visiofirm.config import get_settings
from visiofirm.core.database_errors import server_state, sqlite_code
from visiofirm.core.locks import hold
from visiofirm.errors import StorageFull

logger = logging.getLogger(__name__)

_WORK = "work"
_LOCK = ".lock"  # held as long as the process that made the folder lives
_JUST_MADE = 60  # seconds in which a folder's lock may still be on its way
_WITHOUT_LOCK = 24 * 3600  # where locks tell nothing, what has not changed for so long is left over


def _says_full(error: BaseException) -> bool:
    """Whether the system says so, or SQLite or PostgreSQL of the disk that it is on."""
    return (
        (isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.EDQUOT))
        or sqlite_code(error) & 0xFF == sqlite3.SQLITE_FULL
        or server_state(error) == "53100"
    )


def disk_is_full(error: BaseException) -> bool:
    """Whether this error, or one it was raised from, is a full disk or a used up quota."""
    cause: BaseException | None = error
    while cause is not None:
        if _says_full(cause):
            return True
        cause = cause.__cause__ or cause.__context__
    return False


def full_disk(error: BaseException) -> StorageFull | None:
    """What to say instead of an error nobody expected, when a full disk is behind it."""
    if not disk_is_full(error):
        return None
    full = StorageFull("The server has not enough disk space for this. Free some, then try again")
    full.__cause__ = error
    return full


@contextmanager
def room_for(what: str) -> Iterator[None]:
    """A full disk met here is said as such, and is not an internal error."""
    try:
        yield
    except OSError as exc:
        if not disk_is_full(exc):
            raise
        raise StorageFull(f"Not enough disk space for {what}") from exc


class WorkingFolder:
    """A new folder of this process's own under ``tmp/<kind>``, to be closed when it is not needed.

    :func:`sweep` removes those of the usual kind whose process has died; who makes another kind sees to it.
    """

    def __init__(self, kind: str = _WORK) -> None:
        root = get_settings().tmp_dir / kind
        root.mkdir(parents=True, exist_ok=True)
        self.path = Path(mkdtemp(dir=root))
        self._lock = (self.path / _LOCK).open("wb")
        try:
            hold(self._lock)
        except OSError:
            logger.debug("No file locks in %s: what is left over there goes by its age", root)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()

    def close(self) -> None:
        self.leave()
        rmtree(self.path, ignore_errors=True)

    def leave(self) -> None:
        """Let go of it, with what it holds, as if this process had died."""
        self._lock.close()


def _age(folder: Path) -> float:
    """Seconds since anything in it changed."""
    changed = [path.stat().st_mtime for path in (folder, *folder.rglob("*"))]
    return time.time() - max(changed)


def _just_made(folder: Path) -> bool:
    """Whether its lock may still be on its way: nothing else is in it before that is held."""
    held = [entry.name for entry in folder.iterdir()]
    return held in ([], [_LOCK]) and time.time() - folder.stat().st_mtime < _JUST_MADE


def _is_left_over(folder: Path, held: ExitStack[bool | None]) -> bool:
    """Whether the process that made it has died; its lock is ``held`` then, so that nobody else is told so."""
    try:
        if _just_made(folder):
            return False
        return hold(held.enter_context((folder / _LOCK).open("r+b")))
    except PermissionError:
        return False
    except OSError:  # it has no lock, or the file system knows none
        try:
            return _age(folder) > _WITHOUT_LOCK
        except OSError:  # being removed right now
            return False


@contextmanager
def left_over(kind: str, *older: str) -> Iterator[list[Path]]:
    """The folders of this kind, and of ``older`` names beside them, whose process has died: for one at a time.

    What is not removed in here is there for the next who asks. Of what is, Windows keeps the lock until the end.
    """
    tmp = get_settings().tmp_dir
    folders = [found for pattern in (f"{kind}/*", *older) for found in tmp.glob(pattern) if found.is_dir()]
    with ExitStack() as held:
        left = [folder for folder in folders if _is_left_over(folder, held)]
        yield left
    for folder in left:
        if all(entry.name == _LOCK for entry in folder.glob("*")):
            rmtree(folder, ignore_errors=True)


def sweep() -> None:
    """Remove the working folders whose process has died, and those that 2.0 betas left beside them."""
    with left_over(_WORK, "export-*") as folders:
        for folder in folders:
            rmtree(folder, ignore_errors=True)
