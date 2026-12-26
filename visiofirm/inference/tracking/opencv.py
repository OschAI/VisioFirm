"""Boxes followed by OpenCV's trackers, on the processor."""

from __future__ import annotations

import inspect
import logging
from bisect import bisect
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import cv2

from visiofirm.core.arrays import Bytes
from visiofirm.domain import Annotation, BBox
from visiofirm.errors import ValidationFailed
from visiofirm.inference.boxes import in_frame
from visiofirm.inference.opencv_build import repair_command
from visiofirm.inference.tracking.interpolation import lerp
from visiofirm.inference.tracking.kinds import Frames, Keyframes, Tracks, boxed
from visiofirm.inference.tracking.pairing import match

logger = logging.getLogger(__name__)


class CvTracker(Protocol):
    """What the OpenCV trackers, current and legacy, have in common."""

    def init(self, _image: Bytes, _box: tuple[int, int, int, int], /) -> object: ...

    def update(self, _image: Bytes, /) -> tuple[bool, Sequence[float]]: ...


# Best first: CSRT and MedianFlow follow a change of scale, the rest keep the first box's size.
_CREATED_BY = {
    "csrt": "TrackerCSRT_create",
    "medianflow": "TrackerMedianFlow_create",
    "kcf": "TrackerKCF_create",
    "mil": "TrackerMIL_create",
    "mosse": "TrackerMOSSE_create",
    "boosting": "TrackerBoosting_create",
    "tld": "TrackerTLD_create",
}


def _opencv_trackers() -> dict[str, Callable[[], CvTracker]]:
    """The trackers this cv2 build ships: the legacy ones only come with opencv-contrib."""
    # By name, as OpenCV's types know none of them; what is in both places is newer outside ``legacy``.
    members = dict(inspect.getmembers(cv2))
    older = members.get("legacy")
    built: dict[str, Callable[[], CvTracker]] = dict(inspect.getmembers(older)) | members
    for name in _CREATED_BY.keys() - {name for name, create in _CREATED_BY.items() if create in built}:
        logger.info("OpenCV tracker %s is not in this cv2 build", name)
    return {name: built[create] for name, create in _CREATED_BY.items() if create in built}


OPENCV_TRACKERS = _opencv_trackers()


def missing_trackers() -> list[str]:
    """Those that the build VisioFirm asks for has, and the installed one has not."""
    return [name for name in _CREATED_BY if name not in OPENCV_TRACKERS]


def opencv_tracker(name: str | None = None) -> str:
    """The tracker of this name, or the best there is; refused where this cv2 build does not have it."""
    chosen = name or next(iter(OPENCV_TRACKERS), "csrt")
    if chosen not in OPENCV_TRACKERS:
        remedy = {"hint": repair_command()} if chosen in _CREATED_BY else {}
        raise ValidationFailed(
            "This OpenCV tracker is not in the installed cv2 build",
            tracker_type=chosen,
            options=list(OPENCV_TRACKERS),
            **remedy,
        )
    return chosen


# Below this side some trackers fail an assertion (CSRT, MOSSE) or never return (MIL, Boosting).
MIN_TRACKED_SIDE = 8


@dataclass(slots=True)
class _Followed:
    """One object a tracker follows from a keyframe: its box per frame."""

    seed: Annotation
    tracker: CvTracker
    boxes: dict[int, BBox]


class OpenCvTracker:
    """Every keyframe box, or those of the first keyframe only without ``use_keyframes``."""

    def __init__(self, name: str, *, use_keyframes: bool = False) -> None:
        self._create = OPENCV_TRACKERS[name]
        self._use_keyframes = use_keyframes

    def follow(self, frames: Frames, keyframes: Keyframes, size: tuple[int, int]) -> Tracks:
        keys = keyframes if self._use_keyframes else {(first := min(keyframes)): keyframes[first]}
        seeds = {n: [a for a in group if _trackable(a)] for n, group in keys.items()}
        out: Tracks = {}
        followed: list[_Followed] = []
        for n, image in frames:
            for one in followed:
                found, xywh = one.tracker.update(image)
                if found and (box := in_frame(xywh, size)) is not None:
                    one.boxes[n] = box
            if n in seeds:
                _close_segment(followed, seeds[n], n, out)
                followed = [self._started(image, seed, n, size) for seed in seeds[n]]
        for one in followed:
            _emit(one.seed, one.boxes, {min(one.boxes)}, out)
        return out

    def _started(self, image: Bytes, seed: Annotation, n: int, size: tuple[int, int]) -> _Followed:
        assert seed.box is not None  # which _trackable makes sure of
        tracker = self._create()
        x, y, width, height = (round(v) for v in seed.box.xywh)
        # Rounding may take it a pixel beyond the picture's edge.
        tracker.init(image, (x, y, min(width, size[0] - x), min(height, size[1] - y)))
        return _Followed(seed, tracker, {n: seed.box})


def _trackable(annotation: Annotation) -> bool:
    box = annotation.box
    if box is None:
        return False
    if min(box.width, box.height) < MIN_TRACKED_SIDE:
        logger.warning(
            "Not tracking a %s box of %.0fx%.0f px: too small", annotation.label, box.width, box.height
        )
        return False
    return True


def _close_segment(
    followed: Sequence[_Followed], landing: Sequence[Annotation], end: int, out: Tracks
) -> None:
    """Write one keyframe-to-keyframe segment, pulled onto the keyframe it reaches.

    The drift found on the landing keyframe is spread linearly from none at
    the segment's start to all of it at ``end``, so the track meets both of
    the person's boxes exactly instead of jumping at the second one.
    """
    targets = {i: landing[j].box for i, j in match([one.seed for one in followed], landing)}
    for k, one in enumerate(followed):
        first = min(one.boxes)
        boxes = one.boxes
        if (target := targets.get(k)) is not None:
            if end in boxes:
                boxes = _drifted(boxes, target, first, end)
            boxes[end] = target
        _emit(one.seed, boxes, {first, end}, out)


def _drifted(boxes: Mapping[int, BBox], target: BBox, first: int, end: int) -> dict[int, BBox]:
    dx, dy, dw, dh = (t - b for t, b in zip(target.xywh, boxes[end].xywh, strict=True))
    spread = {}
    for n, box in boxes.items():
        t = (n - first) / (end - first)
        spread[n] = BBox(
            box.x + dx * t, box.y + dy * t, max(1.0, box.width + dw * t), max(1.0, box.height + dh * t)
        )
    return spread


def _emit(seed: Annotation, boxes: Mapping[int, BBox], skip: set[int], out: Tracks) -> None:
    """Every frame from the first box to the last, bridging frames the tracker lost."""
    known = sorted(boxes)
    for n in range(known[0], known[-1] + 1):
        if n in skip:
            continue
        if (box := boxes.get(n)) is None:
            at = bisect(known, n)
            a, b = known[at - 1], known[at]
            box = lerp(boxes[a], boxes[b], (n - a) / (b - a))
        out.setdefault(n, []).append(boxed(seed, box))
