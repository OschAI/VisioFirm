"""Clips whose pictures show their own number, at a rate that varies or not."""

from __future__ import annotations

import struct
from itertools import accumulate
from pathlib import Path

import cv2
import numpy as np

FRAMES, RATE = 60, 30
BITS, CELL = 6, 32
WIDTH, HEIGHT = BITS * CELL, 64
# How often each picture's time is that of one at 30 a second: a dim stretch at 15, then some dropped.
LENGTHS = [1] * 20 + [2] * 20 + [1, 3, 1, 1, 2] * 4
TIMES = [n / RATE for n in accumulate([0, *LENGTHS[:-1]])]


def _picture(number: int) -> np.ndarray:
    """Its number, a bright cell for each bit that is set."""
    image = np.full((HEIGHT, WIDTH, 3), 20, np.uint8)
    for bit in range(BITS):
        if number >> bit & 1:
            image[:, bit * CELL : (bit + 1) * CELL] = 235
    return image


def number_on(image: np.ndarray) -> int:
    return sum(int(image[HEIGHT // 2, bit * CELL + CELL // 2].mean() > 128) << bit for bit in range(BITS))


def number_in(encoded: bytes) -> int:
    return number_on(cv2.imdecode(np.frombuffer(encoded, np.uint8), cv2.IMREAD_COLOR))


def steady(path: Path) -> Path:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), RATE, (WIDTH, HEIGHT))
    for number in range(FRAMES):
        writer.write(_picture(number))
    writer.release()
    return path


def varying(path: Path) -> Path:
    path.write_bytes(_with_lengths(steady(path).read_bytes(), LENGTHS))
    return path


def _with_lengths(data: bytes, lengths: list[int]) -> bytes:
    """The same mp4 with other lengths of its pictures: OpenCV writes none whose rate varies.

    Boxes in boxes, each its size, its name and what is in it. The one of the pictures is last, so it may grow.
    """
    out, at = b"", 0
    while at < len(data):
        size, name = struct.unpack(">I4s", data[at : at + 8])
        inside = data[at + 8 : at + size]
        if name in (b"moov", b"trak", b"mdia", b"minf", b"stbl"):
            inside = _with_lengths(inside, lengths)
        elif name == b"stts":  # how many pictures have which length
            [length] = struct.unpack(">I", inside[12:16])
            rows = b"".join(struct.pack(">II", 1, times * length) for times in lengths)
            inside = struct.pack(">II", 0, len(lengths)) + rows
        elif name == b"edts":  # which part is played: all of it
            name = b"free"
        out += struct.pack(">I4s", len(inside) + 8, name) + inside
        at += size
    return out


def placed_at(path: Path, seconds: float) -> Path:
    """The mp4 with its first picture so long after its beginning, or before it: then what is before is not played.

    Cameras store the first when the sound begins before the picture, programs that trim without encoding the other.
    """
    whole = 60_000  # longer than the clip
    entries = [(whole, round(-seconds * 15360))] if seconds < 0 else [(round(seconds * 1000), -1), (whole, 0)]
    rows = b"".join(struct.pack(">IiI", length, begin, 1 << 16) for length, begin in entries)
    path.write_bytes(_with_edits(path.read_bytes(), struct.pack(">II", 0, len(entries)) + rows))
    return path


def _with_edits(data: bytes, edits: bytes) -> bytes:
    out, at = b"", 0
    while at < len(data):
        size, name = struct.unpack(">I4s", data[at : at + 8])
        inside = data[at + 8 : at + size]
        if name in (b"moov", b"trak"):
            inside = _with_edits(inside, edits)
        elif inside[4:8] == b"elst":
            name, inside = b"edts", struct.pack(">I4s", len(edits) + 8, b"elst") + edits
        out += struct.pack(">I4s", len(inside) + 8, name) + inside
        at += size
    return out


def damaged(path: Path, pictures: range) -> Path:
    """The clip at ``path`` with these pictures broken, as they are stored."""
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_FORMAT, -1])
    packets = []
    while capture.grab():
        packets.append(capture.retrieve()[1].tobytes())
    data = path.read_bytes()
    for number in pictures:
        assert data.count(packets[number]) == 1
        data = data.replace(packets[number], bytes(len(packets[number])))
    path.write_bytes(data)
    return path
