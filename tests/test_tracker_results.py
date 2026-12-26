"""Every tracker stays on an object whose place on each frame is known, on any machine.

Pixels are not compared with recorded ones: decoders and processors round differently, and CSRT is five pixels away
for one grey level in a thousand values. What is asked is an overlap (intersection over union) with the true place.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("cv2")

from model_results import FRAMES, SAM, place, tracked

from visiofirm.domain import BBox
from visiofirm.inference.tracking.opencv import OPENCV_TRACKERS

KEYS = (0, 12)
# The object moves 8 pixels a frame and is 48 wide: a box left behind is under this on the second frame. The least
# exact tracker, KCF, had 0.62 on its worst frame, also with 5 % of the values in the pictures changed.
FOLLOWS = 0.5
# MIL and TLD take samples at random, in each run others, and TLD's box grows for some frames. Their mean over all
# frames of all runs was 0.55 or more in every single run; a box left behind has 0.06, or 0.15 with the second keyframe.
RANDOM, RUNS, FOLLOWS_ROUGHLY = ("mil", "tld"), 5, 0.4
# SAM 2.1 had 0.94: this is about two pixels on each side of 48.
OUTLINES = 0.8


def _overlaps(found: dict[str, list[dict[str, object]]], frames: list[int]) -> list[float]:
    """With the true place, on each of ``frames``; every one has the one object."""
    assert all([one["label"] for one in found.get(str(n), [])] == ["square"] for n in frames), sorted(found)
    return [BBox(*found[str(n)][0]["bounds"]).iou(place(n)) for n in frames]


def _after(*keys: int) -> list[int]:
    return [n for n in range(keys[0], FRAMES) if n not in keys]


@pytest.mark.parametrize("every", [False, True], ids=["first-keyframe", "every-keyframe"])
@pytest.mark.parametrize("name", OPENCV_TRACKERS)
def test_an_opencv_tracker_follows_the_object(cache_dir: Path, name: str, every: bool) -> None:
    runs = [
        _overlaps(
            tracked(cache_dir, KEYS, method="cv2", tracker_type=name, use_keyframes=every), _after(*KEYS)
        )
        for _ in range(RUNS if name in RANDOM else 1)
    ]
    if name in RANDOM:
        assert np.mean(runs) >= FOLLOWS_ROUGHLY
    else:
        assert min(runs[0]) >= FOLLOWS


def test_optical_flow_follows_each_joint(cache_dir: Path) -> None:
    """Three joints on corners of the pattern, 8 pixels further each frame: within 0.4 where it was measured."""
    found = tracked(cache_dir, (2, 12), keypoints=True, method="flow")
    for n in _after(2, 12):
        [one] = found[str(n)]
        true = [(place(n).x + at, place(n).y + at) for at in (8, 24, 40)]
        assert [point[:2] for point in one["points"][:3]] == [pytest.approx(at, abs=1.5) for at in true], n


@pytest.mark.slow
@pytest.mark.skipif(not SAM, reason="its model is not on this machine")
@pytest.mark.parametrize(("keys", "output"), [(KEYS, "bbox"), ((3,), "mask")])
def test_sam2_outlines_the_object(cache_dir: Path, keys: tuple[int, ...], output: str) -> None:
    found = tracked(cache_dir, keys, method="sam2", output_type=output)
    assert min(_overlaps(found, _after(*keys))) >= OUTLINES
