"""Whether a video's file is shorter than it says itself, as a copy that broke off leaves it.

The count of pictures does not tell: Matroska has none, so it is guessed from the length and the rate, and an MP4
counts those that an edit list leaves out too.
"""

from __future__ import annotations

from pathlib import Path
from typing import IO

from visiofirm.services.media.mp4 import boxes

_MATROSKA = b"\x1a\x45\xdf\xa3"
_SEGMENT = 0x18538067
# Of an MP4. Behind them can be anything, which is then taken for a box.
_WITH_PICTURES = (b"mdat", b"moov", b"moof")


def is_cut_short(path: Path) -> bool:
    """False as well for a file that does not say how long it is, as MPEG-TS and a live recording."""
    size = path.stat().st_size
    with path.open("rb") as file:
        begin = file.read(12)
        file.seek(0)
        if begin.startswith(_MATROSKA):
            return _end_of_matroska(file) > size
        if begin.startswith(b"RIFF"):
            return _end_of_riff(file) > size
        return any(end > size and name in _WITH_PICTURES for name, _begin, end in boxes(file, 0, size))


def _end_of_riff(file: IO[bytes]) -> int:
    """AVI: a large one has several of these parts."""
    at = 0
    while (head := file.read(8)).startswith(b"RIFF") and len(head) == 8:
        at += 8 + int.from_bytes(head[4:], "little")
        file.seek(at + at % 2)
    return at


def _end_of_matroska(file: IO[bytes]) -> int:
    """The header, and then all else in one segment."""
    while found := _element(file):
        name, length = found
        if name == _SEGMENT:
            return file.tell() + length
        file.seek(length, 1)
    return 0


def _element(file: IO[bytes]) -> tuple[int, int] | None:
    """The name and length of the next one; None at the end, and where the length is left open."""
    name, length = _number(file), _number(file)
    if name is None or length is None:
        return None
    bits = 7 * length[1]
    value = length[0] & ((1 << bits) - 1)
    return None if value == (1 << bits) - 1 else (name[0], value)


def _number(file: IO[bytes]) -> tuple[int, int] | None:
    """A number that says by its first bit how many bytes it has, with that bit; and how many."""
    first = file.read(1)
    if not first or not first[0]:
        return None
    count = 9 - first[0].bit_length()
    rest = file.read(count - 1)
    return (int.from_bytes(first + rest), count) if len(rest) == count - 1 else None
