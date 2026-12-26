"""File locks: held by one open file at a time, and gone when its process is, however that ended."""

from __future__ import annotations

import sys
from typing import IO


def hold(lock: IO[bytes]) -> bool:
    """Take the lock of this open file if nobody has it, until it is closed.

    An ``OSError`` means that the file system has no locks. On a network folder it depends on how that is
    mounted whether other machines are kept out too: NFS does so unless mounted with ``nolock``.
    """
    try:
        if sys.platform == "win32":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return False
    return True
