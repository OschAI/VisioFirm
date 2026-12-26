"""A video whose first picture is not at the file's beginning, or that was cut without encoding it again.

Frames count from the first picture that is played, here and on the page: the player adds the time of that one.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from numbered_clips import FRAMES, RATE, TIMES, number_on, placed_at, steady, varying

from visiofirm.services.media.frame_times import Clip, FrameTimes, Pictures
from visiofirm.services.media.probing import damage_in, read_video
from visiofirm.services.media.video_file import first_whole, uneven_times

EVEN = [n / RATE for n in range(FRAMES)]
CLIPS = [(steady, EVEN), (varying, TIMES)]
PLACES = [0.7, 0.055, 0.02, -0.5, -0.51, -0.52, -1.0, -1.41]


def _numbers(clip: Clip, most: int, first: int = 0) -> list[int]:
    pictures, found = Pictures(clip, first), []
    while (read := pictures.read())[0] and len(found) < most:
        assert not pictures.damaged
        found.append(number_on(read[1]))
    pictures.release()
    return found


def _played(times: list[float], at: float) -> list[tuple[float, int]]:
    left = [(seconds + at, n) for n, seconds in enumerate(times) if seconds + at > -1e-6]
    return [(seconds - left[0][0], n) for seconds, n in left]


def _shown(played: list[tuple[float, int]], seconds: float) -> int:
    begun = [number for begin, number in played if begin <= seconds]
    return begun[-1] if begun else played[0][1]


@pytest.mark.parametrize("at", PLACES)
@pytest.mark.parametrize(("make", "times"), CLIPS)
def test_a_frame_of_before_has_the_picture_the_page_showed(
    tmp_path: Path, make: Callable[[Path], Path], times: list[float], at: float
) -> None:
    path = placed_at(make(tmp_path / "clip.mp4"), at)
    played = _played(times, at)
    frames = int((played[-1][0]) * RATE)
    clip = Clip(str(path), FrameTimes(RATE))
    expected = [_shown(played, (n + 0.5) / RATE) for n in range(frames)]
    assert _numbers(clip, frames) == expected
    middle = frames // 2
    assert _numbers(clip, frames - middle, middle) == expected[middle:]
    # And in an export, by the place in the file.
    in_file = FrameTimes(RATE, uneven_times(str(path))[0])
    if in_file.of_pictures:
        places = [clip.times.place(n, in_file) for n in range(frames)]
        assert [played[place][1] for place in places] == expected


@pytest.mark.parametrize("at", PLACES)
@pytest.mark.parametrize(("make", "times"), CLIPS)
def test_a_new_video_has_a_frame_for_each_picture_that_is_played(
    tmp_path: Path, make: Callable[[Path], Path], times: list[float], at: float
) -> None:
    path = placed_at(make(tmp_path / "clip.mp4"), at)
    played = _played(times, at)
    read = read_video(path)
    assert read is not None
    assert read[0].frame_count == len(played)
    kept = FrameTimes(read[0].fps, read[1])
    assert _numbers(Clip(str(path), kept), len(played)) == [number for _, number in played]
    # Where the page goes to for each.
    assert [_shown(played, kept.seek_to(n, kept)) for n in range(len(played))] == [n for _, n in played]
    assert damage_in(path, *read, first_whole(str(path))) is None, (
        "what an edit list leaves out is not damaged"
    )
