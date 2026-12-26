"""Keypoints with a per-class skeleton template.

Geometry is ``{"points": [[x, y, v], ...], "bbox": [x, y, w, h]?}``: points
follow the class skeleton's template order, ``v`` is 0 (not labelled),
1 (occluded) or 2 (visible), and the box is the one drawn or one derived from
the labelled points. The class's skeleton (names, edges, colours and flip
pairs) lives on ``project_class.skeleton``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, field_validator

from visiofirm.annotypes.agreement import oks
from visiofirm.annotypes.base import Agreement, TaskExporter
from visiofirm.annotypes.coordinates import derived_bbox, normalise_point, points_of
from visiofirm.annotypes.extended import (
    ImageGeometryType,
)
from visiofirm.annotypes.formats import exporters_of
from visiofirm.core.skeletons import Skeleton
from visiofirm.domain import Annotation, AnnotationKind, BBox, Media
from visiofirm.errors import ValidationFailed, validation_detail

if TYPE_CHECKING:
    from visiofirm.schemas.annotations import AnnotationIn


class KeypointsGeometry(BaseModel):
    """A pose: one ``[x, y, v]`` per template joint."""

    model_config = ConfigDict(extra="forbid")

    points: list[tuple[float, float, int]] = Field(
        min_length=1,
        description="[[x, y, v], ...] in template order; v 0 not labelled, 1 occluded, 2 visible.",
    )
    bbox: tuple[float, float, float, float] | None = Field(
        default=None, description="[x, y, width, height] when drawn; else derived from the points."
    )

    @field_validator("points", mode="before")
    @classmethod
    def _points(cls, value: object) -> object:
        if not isinstance(value, (list, tuple)):
            return value
        out = []
        for raw in value:
            try:
                out.append(normalise_point(raw))
            except ValueError as exc:
                raise ValueError(str(exc)) from None
        return out

    @field_validator("bbox", mode="before")
    @classmethod
    def _bbox(cls, value: object) -> object:
        if value is None or isinstance(value, BBox):
            return value
        if isinstance(value, (list, tuple)):
            if len(value) != 4:
                raise ValueError("bbox needs [x, y, width, height]")
            try:
                values = tuple(float(v) for v in value)
            except OverflowError:
                raise ValueError("bbox needs smaller numbers") from None
            if values[2] <= 0 or values[3] <= 0:
                raise ValueError("bbox needs a positive width and height")
            return values
        return value


def box_of_joints(points: Sequence[tuple[float, float, int]]) -> BBox | None:
    """The box around the labelled joints; all joints when none is labelled."""
    placed = [tuple(point) for point in points if point[2] > 0]
    return derived_bbox(placed or [tuple(point) for point in points])


def _geometry_points(item: AnnotationIn) -> Sequence[object]:
    if item.keypoints:
        return item.keypoints
    geometry = item.geometry or {}
    if isinstance(points := geometry.get("points"), list):
        return points
    return item.points or []


def _geometry_bbox(item: AnnotationIn) -> Sequence[object] | None:
    if isinstance(bbox := (item.geometry or {}).get("bbox"), list):
        return bbox
    return item.bbox or None


class KeypointsType(ImageGeometryType):
    key = "keypoints"
    exporters: Mapping[str, TaskExporter] = exporters_of("keypoints")
    label = "Keypoints"
    icon = "fa-solid fa-person"
    kind = AnnotationKind.KEYPOINTS
    geometry: type[BaseModel] = KeypointsGeometry
    media = frozenset({"image", "video"})
    shares = frozenset({"image", "video"})
    interpolates = True
    agreement: Agreement | None = Agreement("oks", oks)
    importers = frozenset({"COCO", "YOLO", "CVAT_XML"})
    preannotators: Sequence[str] = ("pose",)

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        raw_points = _geometry_points(item)
        raw_bbox = _geometry_bbox(item)
        try:
            geometry = KeypointsGeometry.model_validate({"points": raw_points, "bbox": raw_bbox})
        except ValueError as exc:
            raise ValidationFailed("Keypoints need [x, y, v] points", errors=validation_detail(exc)) from None
        box = (
            BBox.from_sequence(geometry.bbox) if geometry.bbox is not None else box_of_joints(geometry.points)
        )
        return Annotation(
            label=item.label,
            kind=self.kind,
            box=box,
            geometry=geometry.model_dump_json(exclude_none=True),
            confidence=item.confidence,
            origin=item.origin if item.confidence is not None else None,
        )

    def from_coco(self, label: str, raw: Mapping[str, object]) -> Annotation | None:
        keypoints = raw.get("keypoints")
        if not isinstance(keypoints, list) or not keypoints:
            return None
        if len(keypoints) % 3:
            raise ValidationFailed("COCO keypoints must be x, y, v triples")
        points = [(keypoints[i], keypoints[i + 1], keypoints[i + 2]) for i in range(0, len(keypoints), 3)]
        bbox = raw.get("bbox")
        geometry = KeypointsGeometry.model_validate(
            {"points": points, "bbox": bbox if isinstance(bbox, list) and len(bbox) == 4 else None}
        )
        box = (
            BBox.from_sequence(geometry.bbox) if geometry.bbox is not None else box_of_joints(geometry.points)
        )
        return Annotation(
            label=label,
            kind=self.kind,
            box=box,
            geometry=geometry.model_dump_json(exclude_none=True),
        )

    def from_yolo(self, label: str, values: Sequence[float], width: int, height: int) -> Annotation:
        """One YOLO-pose row: class excluded, ``cx cy w h`` then ``x y v`` triples, normalised."""
        if len(values) < 7 or (len(values) - 4) % 3:
            raise ValidationFailed("YOLO pose rows need a box and x, y, v triples")
        cx, cy, bw, bh = (float(v) for v in values[:4])
        box = BBox((cx - bw / 2) * width, (cy - bh / 2) * height, bw * width, bh * height)
        points: list[tuple[float, float, int]] = []
        for index in range(4, len(values), 3):
            x = float(values[index]) * width
            y = float(values[index + 1]) * height
            v = float(values[index + 2])
            if v not in (0.0, 1.0, 2.0):
                raise ValidationFailed("YOLO pose visibility must be 0, 1 or 2")
            points.append((x, y, int(v)))
        geometry = KeypointsGeometry(points=points, bbox=box.xywh)
        return Annotation(
            label=label,
            kind=self.kind,
            box=box,
            geometry=geometry.model_dump_json(exclude_none=True),
        )


def validate_skeleton(annotation: Annotation, skeleton: Skeleton | None) -> None:
    """Refuse a pose whose points do not match its class's template count."""
    if skeleton is None:
        return
    points = points_of(annotation)
    if len(points) != len(skeleton.points):
        raise ValidationFailed(
            "This class's skeleton has a different number of points",
            label=annotation.label,
            expected=len(skeleton.points),
            given=len(points),
        )


def mirror_points(
    points: Sequence[tuple[float, float, int]], skeleton: Skeleton | None
) -> list[tuple[float, float, int]]:
    """Flip a pose left to right about its own box, swapping each flip pair."""
    placed = [p for p in points if p[2] > 0]
    if not placed:
        return list(points)
    xs = [p[0] for p in placed]
    centre = (min(xs) + max(xs)) / 2
    pairs = {index: index for index in range(len(points))}
    if skeleton is not None:
        for left, right in skeleton.flip:
            if left < len(points) and right < len(points):
                pairs[left] = right
                pairs[right] = left
    out: list[tuple[float, float, int]] = [(0.0, 0.0, 0)] * len(points)
    for index, (x, y, v) in enumerate(points):
        target = pairs[index]
        out[target] = (0.0, 0.0, 0) if v == 0 else (2 * centre - x, y, v)
    return out


KEYPOINTS_TYPE = KeypointsType()

__all__ = [
    "KEYPOINTS_TYPE",
    "KeypointsGeometry",
    "KeypointsType",
    "mirror_points",
    "validate_skeleton",
]
