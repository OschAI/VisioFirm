"""Putting the chunks of an uploaded file together, once however often it is asked for."""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from visiofirm.core.locks import hold
from visiofirm.core.scratch import room_for
from visiofirm.errors import Conflict, NotFound, ValidationFailed

# How long whoever asks again waits for the first one's answer.
WAITS = 30.0
_WHOLE = "whole"  # the file while it is written, beside its chunks


def assemble(chunks: Path, target: Path, *, total: int, checksum: str | None) -> int:
    """Join ``total`` chunks as ``target``; its size. Who asks meanwhile, or again, gets the same answer.

    The chunks are set aside meanwhile, so that one sent anew does not get in between. A server that is
    killed leaves them there, and its lock goes with it: whoever has the lock puts them back.
    """
    taken = chunks.with_name(f".assembling-{chunks.name}")
    answer = chunks.with_name(f".assembled-{chunks.name}")
    with _alone(chunks.with_name(f".lock-{chunks.name}"), target.name) as sure:
        if taken.is_dir():
            if not sure:
                raise Conflict(
                    "This file is being assembled, or a server stopped while it was: ask again in a moment,"
                    " or discard this upload and send it anew",
                    filename=target.name,
                )
            if answer.is_file():  # it was done, but for these
                shutil.rmtree(taken, ignore_errors=True)
            else:
                _put_back(taken, chunks)
        if missing := [i for i, part in enumerate(_parts(chunks, total)) if not part.is_file()]:
            if (size := _answered(answer, target, checksum)) is not None:
                return size
            raise ValidationFailed("Upload is incomplete", filename=target.name, missing_chunks=missing)
        answer.unlink(missing_ok=True)  # first: beside chunks set aside it says that they are done with
        chunks.rename(taken)
        try:
            size, digest = _join(taken, total, target, checksum)
            answer.write_text(json.dumps([target.name, size, digest]), encoding="utf-8")
        except BaseException:
            _put_back(taken, chunks)
            raise
        shutil.rmtree(taken, ignore_errors=True)
        return size


@contextmanager
def _alone(place: Path, filename: str) -> Iterator[bool]:
    """Nobody else assembles this file meanwhile; False where the file system has no locks to say so."""
    until = time.monotonic() + WAITS
    try:
        with place.open("ab") as lock:
            while (held := _held(lock)) is False:
                if time.monotonic() > until:
                    raise Conflict("This file is being assembled: ask again in a moment", filename=filename)
                time.sleep(0.05)
            yield held is not None
    except FileNotFoundError:
        if place.exists():
            raise
        raise NotFound("Upload not found") from None  # discarded this very moment


def _held(lock: IO[bytes]) -> bool | None:
    """None where there are no locks."""
    try:
        return hold(lock)
    except OSError:
        return None


def _parts(chunks: Path, total: int) -> list[Path]:
    return [chunks / f"chunk-{i:06d}" for i in range(total)]


def _answered(answer: Path, target: Path, checksum: str | None) -> int | None:
    """The size that was answered for this file, if it was assembled before and is still there."""
    try:
        name, size, digest = json.loads(answer.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if name != target.name or not target.is_file():
        return None
    _check(digest, checksum, target)
    return int(size)


def _check(digest: str, checksum: str | None, target: Path) -> None:
    if checksum and digest != checksum:
        raise ValidationFailed("File corrupted in transit", filename=target.name)


def _join(taken: Path, total: int, target: Path, checksum: str | None) -> tuple[int, str]:
    """The file, written beside its chunks: a folder made for it would bring a discarded upload back."""
    digest, size = hashlib.md5(), 0
    whole = taken / _WHOLE
    with room_for("this file"):
        with whole.open("wb") as sink:
            for part in _parts(taken, total):
                data = part.read_bytes()
                digest.update(data)
                size += sink.write(data)
        _check(digest.hexdigest(), checksum, target)
        whole.replace(target)
    return size, digest.hexdigest()


def _put_back(taken: Path, chunks: Path) -> None:
    """The chunks again as they were, so that a damaged one can be sent anew; one sent meanwhile stays."""
    (taken / _WHOLE).unlink(missing_ok=True)
    chunks.mkdir(exist_ok=True)
    for part in taken.iterdir():
        if not (chunks / part.name).exists():
            part.rename(chunks / part.name)
    shutil.rmtree(taken, ignore_errors=True)
