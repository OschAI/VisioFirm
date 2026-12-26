"""The objects of the seeded projects: every kind of geometry, under names that are hard to write down."""

from __future__ import annotations

import json
from dataclasses import replace

from visiofirm.annotypes.coordinates import derived_bbox
from visiofirm.core.fields import AttributeDef, dump_values
from visiofirm.core.skeletons import Skeleton
from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D, Mask, Polygon

# An ampersand, tag, comma and quotes; a formula; a line end and an emoji. The last class has no object.
RESEARCH, FORMULA, TWO_LINES, UNUSED = 'R&D <x>, "1"', "=2+3", "two\nlines 🚗", "unused"
CLASSES = [RESEARCH, FORMULA, TWO_LINES, UNUSED]
NOTE = '=1+1, "q" & <z>; é\nnext 🚗'
VALUES = {"difficult": True, "colour": 'a, "b"', "tags": ["x|y", "z, w"], "score": 2.5, "note": NOTE}
ATTRIBUTES = {
    RESEARCH: [
        AttributeDef(key="difficult", type="bool"),
        AttributeDef(key="colour", type="select", options=["red", 'a, "b"']),
        AttributeDef(key="tags", type="multi", options=["x|y", "z, w", "=1"]),
        AttributeDef(key="score", type="number"),
        AttributeDef(key="note", type="text"),
    ],
    FORMULA: [AttributeDef(key="difficult", type="bool", default=False)],
}
SKELETONS = {
    RESEARCH: Skeleton(
        name="Stick & <co>",
        points=[
            {"name": 'top, "1"', "color": "#00ff10"},
            {"name": "left & <l>"},
            {"name": "=right 🚗"},
        ],
        edges=[(0, 1), (0, 2)],
        flip=[(1, 2)],
    ),
    FORMULA: Skeleton(points=["a", "b"], edges=[(1, 0)]),
}


def _box(label: str, *xywh: float) -> Annotation:
    return Annotation(label, AnnotationKind.RECT, box=BBox(*xywh))


def _turned(label: str, rotation: float, *xywh: float) -> Annotation:
    return Annotation(label, AnnotationKind.OBBOX, box=BBox(*xywh), rotation=rotation)


def _polygon(label: str, *points: float) -> Annotation:
    return Annotation(label, AnnotationKind.POLYGON, polygon=Polygon.from_flat(points))


def _mask(label: str, width: int, height: int, *xywh: int) -> Annotation:
    """The pixels of a rectangle, as the runs down the columns that are stored."""
    x, y, w, h = xywh
    inside = [x <= at // height < x + w and y <= at % height < y + h for at in range(width * height)]
    counts, last = [0], False
    for value in inside:
        if value != last:
            counts.append(0)
            last = value
        counts[-1] += 1
    return Annotation(label, AnnotationKind.MASK, box=BBox(*xywh), mask=Mask(height, width, tuple(counts)))


def _solid(label: str, box: BBox | None, *numbers: float) -> Annotation:
    return Annotation(label, AnnotationKind.BOX3D, box=box, box3d=Box3D(*numbers))


def _pose(label: str, *points: tuple[float, float, int], box: BBox | None = None) -> Annotation:
    geometry: dict[str, object] = {"points": points}
    if box is not None:
        geometry["bbox"] = box.xywh
    around = box or derived_bbox([point for point in points if point[2]])
    return Annotation(label, AnnotationKind.KEYPOINTS, box=around, geometry=json.dumps(geometry))


def _line(label: str, *points: tuple[float, float]) -> Annotation:
    geometry = json.dumps({"points": points})
    return Annotation(label, AnnotationKind.POLYLINE, box=derived_bbox(points), geometry=geometry)


def _point(label: str, x: float, y: float) -> Annotation:
    return Annotation(label, AnnotationKind.POINT, geometry=json.dumps({"x": x, "y": y}))


def _text(shape: Annotation, text: str, order: int | None, **meta: str | float) -> Annotation:
    stored = {"language": "en", "script": "printed", "legibility": "legible", "granularity": "line"} | meta
    return replace(shape, text=text, reading_order=order, text_meta=json.dumps(stored, sort_keys=True))


def _with(shape: Annotation, **values: object) -> Annotation:
    return replace(shape, attributes=dump_values(values))


# By annotation type: the objects of the first picture (32 by 24), the second (24 by 32) and the third.
OBJECTS: dict[str, tuple[list[Annotation], list[Annotation], list[Annotation]]] = {
    "box": (
        [_with(_box(RESEARCH, 3.25, 5.123456789, 10.5, 7), **VALUES), _box(TWO_LINES, 16, 2, 9, 20)],
        [_with(_box(FORMULA, 1, 20, 8, 6), difficult=False)],
        [_box(RESEARCH, 7, 3, 20.125, 11)],
    ),
    "obb": (
        [
            _with(_turned(RESEARCH, 30.0, 6, 7, 14, 6), **VALUES),
            _turned(TWO_LINES, 0.0, 16, 2, 9, 20),
        ],
        [_with(_turned(FORMULA, -12.5, 5.5, 18, 12, 8), difficult=False)],
        [_turned(RESEARCH, 90.0, 7, 3, 14, 11)],
    ),
    "polygon": (
        [
            _with(_polygon(RESEARCH, 2, 3, 14.5, 4.123456789, 12, 16, 3, 13), **VALUES),
            _polygon(TWO_LINES, 16, 2, 30, 6, 20, 22),
        ],
        [_with(_polygon(FORMULA, 2, 16, 20, 18, 9, 30), difficult=False)],
        # A plain box, which a client may put into a task of polygons.
        [
            _polygon(RESEARCH, 8, 3, 26, 3, 26, 19, 17, 11, 8, 19),
            _with(_box(FORMULA, 1, 1, 5, 4), difficult=False),
        ],
    ),
    "classification": (
        [_with(Annotation(RESEARCH, AnnotationKind.CLASSIFICATION), **VALUES)],
        [_with(Annotation(FORMULA, AnnotationKind.CLASSIFICATION), difficult=False)],
        [Annotation(TWO_LINES, AnnotationKind.CLASSIFICATION)],
    ),
    "mask": (  # the second mask of the first picture lies partly under the first
        [_mask(TWO_LINES, 32, 24, 2, 3, 12, 9), _with(_mask(RESEARCH, 32, 24, 8, 6, 20, 14), **VALUES)],
        [_with(_mask(FORMULA, 24, 32, 0, 20, 10, 12), difficult=False)],
        [_mask(RESEARCH, 32, 24, 5, 5, 4, 4)],
    ),
    "box3d": (
        [
            _with(
                _solid(RESEARCH, BBox(3.255, 5, 10.5, 7), 0.51239, 1.2, 8, 4.2, 1.8, 1.5, 0.3, 0.05, -0.02),
                **VALUES,
            ),
            _solid(TWO_LINES, None, -2, 1, 14, 11, 2.5, 3.2, -1.1),
        ],
        [_with(_solid(FORMULA, BBox(1, 20, 8, 6), 1, 0.5, 6, 2, 1, 1.25), difficult=False)],
        [_solid(RESEARCH, BBox(7, 3, 20, 11), 0, 0, 5, 1, 2, 3, 3.0)],
    ),
    "keypoints": (
        [
            _with(_pose(RESEARCH, (4.5, 3, 2), (2, 14.123456789, 1), (0, 0, 0)), **VALUES),
            _pose(TWO_LINES, (16, 2, 2), (30, 20, 2)),
        ],
        [_with(_pose(FORMULA, (3, 18, 2), (12, 30, 2), box=BBox(1, 16, 14, 15)), difficult=False)],
        [_pose(RESEARCH, (8, 3, 1), (26, 5, 2), (17, 19, 2))],
    ),
    "polyline": (
        [
            _with(_line(RESEARCH, (2, 3), (14.5, 4.123456789), (12, 16)), **VALUES),
            _line(TWO_LINES, (16, 2), (30, 20)),
        ],
        [_with(_line(FORMULA, (2, 16), (20, 18), (9, 30)), difficult=False)],
        [_line(RESEARCH, (8, 19), (26, 3))],
    ),
    "point": (
        [_with(_point(RESEARCH, 2.5, 3.123456789), **VALUES), _point(TWO_LINES, 16, 20)],
        [_with(_point(FORMULA, 20, 30), difficult=False)],
        [_point(RESEARCH, 8, 19)],
    ),
    "text_region": (
        [
            _text(_box(RESEARCH, 3.25, 5.126, 10.5, 7), NOTE, 2, language="de-CH", granularity="block"),
            _text(_turned(FORMULA, 30.0, 14, 7, 14, 6), "=a\tb, c", 1, script="handwritten", confidence=0.5),
            _text(_polygon(TWO_LINES, 16, 2, 30, 6, 20, 22), "no order", None, granularity="word"),
        ],
        [_text(_box(FORMULA, 1, 20, 8, 6), "cannot be read", 1, legibility="illegible")],
        [_text(_polygon(RESEARCH, 7, 3, 27, 3, 27, 14, 7, 14), "", 1, legibility="partly")],
    ),
}
