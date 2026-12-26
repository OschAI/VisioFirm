"""The objects of the seeded videos, by annotation type and frame; the pictures are 192 by 64."""

from __future__ import annotations

import json
from dataclasses import replace

from formats.shapes import FORMULA, NOTE, RESEARCH, TWO_LINES
from visiofirm.annotypes.coordinates import derived_bbox
from visiofirm.core.fields import dump_values
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon

CLIPS = ("a & b, 'c'.mp4", "=1+1..é🚗.mp4")  # the second one's rate varies
_VALUES = dump_values({"difficult": True, "score": 2.5, "tags": ["x|y", "z, w"], "note": NOTE})


def _box(label: str, x: float, y: float, w: float, h: float) -> Annotation:
    return Annotation(label, AnnotationKind.RECT, box=BBox(x, y, w, h))


def _corner(label: str, x: float, y: float, w: float, h: float) -> Annotation:
    """The rectangle without its lower right quarter."""
    points = [x, y, x + w, y, x + w, y + h / 2, x + w / 2, y + h / 2, x + w / 2, y + h, x, y + h]
    return Annotation(label, AnnotationKind.POLYGON, polygon=Polygon.from_flat(points))


def _pose(label: str, x: float, y: float, w: float, h: float) -> Annotation:
    points = [(x, y, 2), (x + w, y, 1), (x, y + h, 2), (0, 0, 0)]
    points = points[1:] if label == RESEARCH else points[:2]
    box = derived_bbox([point for point in points if point[2]])
    return Annotation(label, AnnotationKind.KEYPOINTS, box=box, geometry=json.dumps({"points": points}))


_DRAWN = {"box": _box, "polygon": _corner, "keypoints": _pose}
Drawn = list[tuple[Annotation, bool]]  # and whether it is of its class's track
FRAMES: dict[str, dict[tuple[str, int], Drawn]] = {
    kind: {
        (CLIPS[0], 0): [
            (replace(draw(RESEARCH, 16.25, 0, 64, 32), attributes=_VALUES), True),
            (draw(FORMULA, 128, 16.123456789, 32, 32), False),
        ],
        (CLIPS[0], 12): [
            (draw(TWO_LINES, 96, 0.5, 64, 64), True),
            (draw(RESEARCH, 32, 16, 64, 32), True),
        ],
        (CLIPS[1], 25): [(draw(FORMULA, 0, 32, 32, 32), True)],
    }
    for kind, draw in _DRAWN.items()
}
