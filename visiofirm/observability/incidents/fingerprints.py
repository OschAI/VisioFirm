"""What makes two errors the same incident."""

from __future__ import annotations

import hashlib
import re
import traceback
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parents[2]

_ID_LENGTH = 12
_MESSAGE_LIMIT = 500
_VARIABLE = re.compile(r"'[^']*'|\"[^\"]*\"|0x[0-9a-f]+|\d+")


def type_name(exc: BaseException) -> str:
    kind = type(exc)
    return kind.__qualname__ if kind.__module__ == "builtins" else f"{kind.__module__}.{kind.__qualname__}"


def own_frames(exc: BaseException) -> list[str]:
    """``visiofirm/api/v1/annotations.py:put_annotations`` for each frame in VisioFirm's code."""
    frames = []
    for frame in traceback.extract_tb(exc.__traceback__):
        path = Path(frame.filename).resolve()
        if path.is_relative_to(PACKAGE_DIR):
            frames.append(f"visiofirm/{path.relative_to(PACKAGE_DIR).as_posix()}:{frame.name}")
    return frames


def fingerprint(source: str, title: str, culprit: str, frames: list[str], message: str) -> str:
    """The group's id: the start of a hash of what defines it.

    Without frames of our own, the message's shape (quotes and numbers blanked) stands in.
    """
    parts = [source, title, culprit, *frames]
    if not frames:
        parts.append(_VARIABLE.sub("?", message.lower()))
    return hashlib.sha256("\n".join(parts).encode(errors="replace")).hexdigest()[:_ID_LENGTH]


def first_line(text: str) -> str:
    return (text.strip().splitlines() or [""])[0][:_MESSAGE_LIMIT]
