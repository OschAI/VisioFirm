"""Which pictures of an MP4 or MOV file are played, by its boxes: one cut without encoding still has others."""

from __future__ import annotations

import re
import struct
from bisect import bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import accumulate, chain, repeat
from pathlib import Path
from typing import IO

_HOLDING = (b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts")
_WANTED = (b"mdhd", b"hdlr", b"elst", b"stts", b"ctts", b"stss")


def boxes(file: IO[bytes], at: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    """The name of each box between two places in a file, where its content begins and where it ends.

    What is no box ends them. The last can say that it ends behind the file.
    """
    while at + 8 <= end:
        file.seek(at)
        head = file.read(16)
        length, name, begin = int.from_bytes(head[:4]), head[4:8], at + 8
        if length == 1:
            length, begin = int.from_bytes(head[8:]), at + 16
        elif length == 0:
            length = end - at
        if length < begin - at or not re.fullmatch(rb"[ -~\xa9]{4}", name):
            return
        yield name, begin, at + length
        at += length


@dataclass(frozen=True, slots=True)
class Told:
    """The seconds of the pictures in the order they are stored, from the first that is played, and the keyframes.

    One before zero is left out by the file's edit list: it is only there for others to be decoded.
    """

    times: Sequence[float]
    keys: Sequence[int]

    def played(self, read: list[float]) -> list[float]:
        """Of the times of the pictures that were read, from any zero, those of the played ones.

        All of them if they are not these pictures. Reading begins at a keyframe before the first that is played.
        """
        begin = next(number for number, seconds in enumerate(self.times) if seconds >= 0)
        for key in reversed(self.keys[: bisect_right(self.keys, begin)]):
            there = self.times[key : key + len(read)]
            # At a steady rate the times fit every keyframe: only the right one has as many pictures behind it.
            if len(there) == len(read) and all(
                abs((a - read[0]) - (b - there[0])) < 0.002 for a, b in zip(read, there, strict=True)
            ):
                return [a for a, b in zip(read, there, strict=True) if b >= 0]
        return read


def times_in_boxes(path: str) -> Told | None:
    """None for a file that does not say it."""
    try:
        with Path(path).open("rb") as file:
            for name, begin, end in list(boxes(file, 0, Path(path).stat().st_size)):
                if name == b"moov":
                    tracks = [
                        dict(_inside(file, *at))
                        for name, *at in list(boxes(file, begin, end))
                        if name == b"trak"
                    ]
                    return next((_times(track) for track in tracks if track[b"hdlr"][8:12] == b"vide"), None)
    except (KeyError, struct.error, ZeroDivisionError):
        pass
    return None


def _inside(file: IO[bytes], begin: int, end: int) -> Iterator[tuple[bytes, bytes]]:
    for name, at, to in list(boxes(file, begin, end)):
        if name in _HOLDING:
            yield from _inside(file, at, to)
        elif name in _WANTED:
            file.seek(at)
            yield name, file.read(to - at)


def _times(track: dict[bytes, bytes]) -> Told | None:
    lengths = chain.from_iterable(repeat(length, count) for count, length in _rows(track[b"stts"], ">II"))
    begins = list(accumulate(lengths, initial=0))[:-1]
    later = chain.from_iterable(repeat(by, count) for count, by in _rows(track.get(b"ctts", bytes(8)), ">Ii"))
    media = [begin + by for begin, by in zip(begins, chain(later, repeat(0)), strict=False)]
    cut = _cut(track[b"elst"]) if b"elst" in track else min(media, default=0)
    first = min((at for at in media if at >= cut), default=None)
    if first is None:
        return None
    [scale] = struct.unpack_from(">I", track[b"mdhd"], 20 if track[b"mdhd"][0] == 1 else 12)
    if b"stss" in track:
        keys = [number - 1 for (number,) in _rows(track[b"stss"], ">I")]
    else:
        keys = list(range(len(media)))
    return Told([(at - first) / scale for at in media], keys)


def _rows(box: bytes, row: str) -> Iterator[tuple[int, ...]]:
    [count] = struct.unpack(">I", box[4:8])
    return struct.iter_unpack(row, box[8 : 8 + count * struct.calcsize(row)])


def _cut(box: bytes) -> int:
    """Where in the track playing begins; an entry before it can be a pause."""
    rows = _rows(box, ">Qqi" if box[0] == 1 else ">Iii")
    return next((begin for _length, begin, _speed in rows if begin >= 0), 0)
