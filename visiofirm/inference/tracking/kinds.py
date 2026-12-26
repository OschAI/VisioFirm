"""What every way of tracking is given and gives."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Protocol

from visiofirm.annotypes.coordinates import points_of
from visiofirm.annotypes.keypoints import box_of_joints
from visiofirm.core.arrays import Bytes
from visiofirm.domain import Annotation, AnnotationKind, BBox

Keyframes = Mapping[int, Sequence[Annotation]]
Tracks = dict[int, list[Annotation]]
# A video's frames in order with their numbers, BGR as OpenCV reads them.
Frames = Iterable[tuple[int, Bytes]]
# x, y and 0 (not there), 1 (hidden) or 2 (seen).
Joint = tuple[float, float, int]
NOWHERE: Joint = (0.0, 0.0, 0)


class Tracker(Protocol):
    def follow(self, frames: Frames, keyframes: Keyframes, size: tuple[int, int]) -> Tracks:
        """Each object of the keyframes on the other frames, of which the first is the earliest keyframe's."""


def boxed(one: Annotation, box: BBox) -> Annotation:
    """The object ``one``, found at ``box`` on another frame."""
    return Annotation(
        one.label,
        AnnotationKind.RECT,
        box=box,
        confidence=1.0,
        track_id=one.track_id,
        attributes=one.attributes,
    )


def posed(one: Annotation, joints: Sequence[Joint]) -> Annotation:
    """The object ``one`` with its joints there on another frame; its box follows them."""
    return replace(
        pose(one.label, joints, box_of_joints(joints)), track_id=one.track_id, attributes=one.attributes
    )


def pose(label: str, joints: Sequence[Joint], box: BBox | None) -> Annotation:
    return Annotation(
        label,
        AnnotationKind.KEYPOINTS,
        box=box,
        geometry=json.dumps({"points": joints}, separators=(",", ":")),
        confidence=1.0,
    )


def joints_of(annotation: Annotation) -> list[Joint]:
    return [(float(x), float(y), int(seen)) for x, y, seen in points_of(annotation)]
