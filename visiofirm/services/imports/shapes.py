"""An annotation out of the shape that a file holds; None for a shape with too few points."""

from __future__ import annotations

from collections.abc import Sequence

from visiofirm.annotypes import AnnotationType
from visiofirm.annotypes.coordinates import derived_bbox
from visiofirm.annotypes.keypoints import KeypointsGeometry
from visiofirm.annotypes.point import PointGeometry
from visiofirm.annotypes.polyline import PolylineGeometry
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon
from visiofirm.errors import ValidationFailed
from visiofirm.services.imports.values import Pair

LEAST = 1e-3  # the side of a box that a file gives none


def holds(kind: str, shape: str) -> bool:
    """Whether a task of this type has such a shape: its own, and a box among polygons or turned boxes."""
    return shape == kind or (kind in ("polygon", "obb") and shape == "box")


def kept_by(
    kind: AnnotationType,
    label: str,
    *,
    box: BBox | None = None,
    points: Sequence[float] | None = None,
    rotation: float = 0.0,
) -> Annotation | None:
    """What an annotation type keeps of a box or an outline; None when it holds no such shape."""
    try:
        return kind.from_import(label, box=box, polygon=points, rotation=rotation)
    except ValidationFailed:
        return None


def box(label: str, x: float, y: float, width: float, height: float) -> Annotation:
    held = BBox(x, y, max(width, LEAST), max(height, LEAST))
    return Annotation(label=label, kind=AnnotationKind.RECT, box=held)


def turned_box(label: str, held: BBox, rotation: float) -> Annotation:
    return Annotation(label=label, kind=AnnotationKind.OBBOX, box=held, rotation=rotation)


def box_around(label: str, points: Sequence[Pair]) -> Annotation | None:
    """The box that has these points for opposite corners."""
    if len(points) < 2:
        return None
    xs, ys = [x for x, _y in points], [y for _x, y in points]
    return box(label, min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def polygon(label: str, points: Sequence[Pair]) -> Annotation | None:
    if len(points) < 3:
        return None
    held = Polygon.from_pairs(points).enclosing(label)
    return Annotation(label=label, kind=AnnotationKind.POLYGON, polygon=held)


def line(label: str, points: Sequence[Pair]) -> Annotation | None:
    if len(points) < 2:
        return None
    geometry = PolylineGeometry(points=list(points))
    return Annotation(
        label=label,
        kind=AnnotationKind.POLYLINE,
        box=derived_bbox(geometry.points),
        geometry=geometry.model_dump_json(),
    )


def point(label: str, points: Sequence[Pair]) -> Annotation | None:
    """The first of the points."""
    if not points:
        return None
    geometry = PointGeometry(x=points[0][0], y=points[0][1])
    return Annotation(label=label, kind=AnnotationKind.POINT, geometry=geometry.model_dump_json())


def pose(label: str, joints: Sequence[tuple[float, float, int]]) -> Annotation | None:
    if not joints:
        return None
    geometry = KeypointsGeometry(points=list(joints))
    placed = [joint for joint in geometry.points if joint[2] > 0] or geometry.points
    return Annotation(
        label=label,
        kind=AnnotationKind.KEYPOINTS,
        box=derived_bbox(placed),
        geometry=geometry.model_dump_json(exclude_none=True),
    )
