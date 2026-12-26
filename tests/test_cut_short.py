"""A video whose file was copied only in part: the import says so, and says nothing of a whole one."""

from __future__ import annotations

import struct
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
import pytest
from numbered_clips import FRAMES, placed_at, steady, varying

from visiofirm.services.media.cut_short import is_cut_short
from visiofirm.services.media.probing import damage_in, read_video
from visiofirm.services.media.video_file import first_whole


def _front(path: Path) -> Path:
    """The mp4 with its index before its pictures, as for the web: a part of it can be opened."""
    data, boxes, at = path.read_bytes(), {}, 0
    while at < len(data):
        size, name = struct.unpack(">I4s", data[at : at + 8])
        boxes[name], at = data[at : at + size], at + size
    index = bytearray(boxes[b"moov"])
    table = index.index(b"stco") + 8
    [count] = struct.unpack(">I", index[table : table + 4])
    places = struct.unpack(f">{count}I", index[table + 4 : table + 4 + 4 * count])
    struct.pack_into(f">{count}I", index, table + 4, *(place + len(index) for place in places))
    before = data[: data.index(boxes[b"mdat"])]
    path.write_bytes(before + bytes(index) + boxes[b"mdat"])
    return path


def _written(path: Path, codec: str) -> Path:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*codec), 30, (192, 64))
    noise = np.random.default_rng(1)
    for _ in range(FRAMES):
        writer.write(noise.integers(0, 255, (64, 192, 3), np.uint8))
    writer.release()
    return path


def _part(path: Path, share: float = 0.6) -> Path:
    data = path.read_bytes()
    path.write_bytes(data[: int(len(data) * share)])
    return path


def _said(path: Path) -> str | None:
    read = read_video(path)
    assert read is not None
    return damage_in(path, *read, first_whole(str(path)))


@pytest.mark.parametrize("make", [steady, varying])
def test_a_part_of_an_mp4_says_how_many_of_its_pictures_are_there(
    tmp_path: Path, make: Callable[[Path], Path]
) -> None:
    path = _part(_front(make(tmp_path / "clip.mp4")))
    there = read_video(path)[0].frame_count
    assert 0 < there < FRAMES
    assert f"ends too early: {there} of its {FRAMES} pictures" in _said(path)


def test_pictures_that_an_edit_list_leaves_out_are_not_counted_as_missing(tmp_path: Path) -> None:
    path = _part(_front(placed_at(varying(tmp_path / "clip.mp4"), -0.5)), 0.8)
    assert f"of its {FRAMES - 15} pictures" in _said(path)


@pytest.mark.parametrize(
    ("name", "codec"), [("clip.mkv", "mp4v"), ("clip.avi", "MJPG"), ("clip.webm", "VP80")]
)
def test_a_part_of_another_file_is_said_too(tmp_path: Path, name: str, codec: str) -> None:
    path = _written(tmp_path / name, codec)
    assert _said(path) is None
    assert "ends too early" in _said(_part(path))


@pytest.mark.parametrize("make", [steady, varying])
def test_a_whole_file_is_not_said_to_be_cut(tmp_path: Path, make: Callable[[Path], Path]) -> None:
    path = _front(make(tmp_path / "clip.mp4"))
    data = path.read_bytes()
    assert _said(path) is None
    at = data.index(b"mdat") - 4
    # The last box may leave its length open, or give it in eight bytes, and other things may follow it.
    path.write_bytes(data[:at] + bytes(4) + data[at + 4 :])
    assert _said(path) is None
    size = struct.pack(">I4sQ", 1, b"mdat", len(data) - at + 8)
    path.write_bytes(data[:at] + size + data[at + 8 :])
    assert not is_cut_short(path)
    path.write_bytes(path.read_bytes()[:-100])
    assert is_cut_short(path)
    path.write_bytes(data + b"\0" * 5000)
    assert _said(path) is None
    path.write_bytes(data + b"not a box at all")
    assert _said(path) is None


@pytest.mark.parametrize("wrong", [-1, 1, 20])
def test_a_wrong_count_alone_is_no_alarm(tmp_path: Path, wrong: int) -> None:
    """Of the pictures, in an AVI: some programs write one too many or none."""
    path = _written(tmp_path / "clip.avi", "MJPG")
    data = bytearray(path.read_bytes())
    for name, after in ((b"avih", 24), (b"strh", 40)):
        place = data.index(name) + after
        assert struct.unpack_from("<I", data, place) == (FRAMES,)
        struct.pack_into("<I", data, place, FRAMES + wrong)
    path.write_bytes(data)
    assert _said(path) is None
