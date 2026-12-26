"""Points: one x, y location, ``{"x": x, "y": y}``."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from visiofirm.annotypes.base import TaskExporter
from visiofirm.annotypes.coordinates import point_of
from visiofirm.annotypes.extended import ImageGeometryType
from visiofirm.annotypes.formats import exporters_of
from visiofirm.domain import Annotation, AnnotationKind, BBox, Media
from visiofirm.errors import ValidationFailed, validation_detail

if TYPE_CHECKING:
    from visiofirm.schemas.annotations import AnnotationIn


class PointGeometry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float


def _raw_xy(item: AnnotationIn) -> tuple[object, object]:
    if item.points:
        first = item.points[0]
        if isinstance(first, dict):
            return first.get("x"), first.get("y")
        if len(first) >= 2:
            return first[0], first[1]
    if item.geometry is not None and "x" in item.geometry and "y" in item.geometry:
        return item.geometry["x"], item.geometry["y"]
    if item.x is not None and item.y is not None:
        return item.x, item.y
    raise ValidationFailed("A point needs geometry {x, y}")


class PointType(ImageGeometryType):
    key = "point"
    exporters: Mapping[str, TaskExporter] = exporters_of("point")
    label = "Point"
    icon = "fa-solid fa-location-dot"
    kind = AnnotationKind.POINT
    geometry: type[BaseModel] = PointGeometry
    importers = frozenset({"COCO", "CVAT_XML", "LABEL_STUDIO", "LABELME"})

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        x, y = _raw_xy(item)
        try:
            geometry = PointGeometry.model_validate({"x": x, "y": y})
        except ValueError as exc:
            raise ValidationFailed("A point needs numeric x and y", errors=validation_detail(exc)) from None
        return Annotation(
            label=item.label,
            kind=self.kind,
            geometry=geometry.model_dump_json(),
            confidence=item.confidence,
            origin=item.origin if item.confidence is not None else None,
        )

    def extent(self, annotation: Annotation) -> BBox | None:
        x, y = point_of(annotation)
        return BBox(x - 1.0, y - 1.0, 2.0, 2.0)

    def from_coco(self, label: str, raw: Mapping[str, object]) -> Annotation | None:
        keypoints = raw.get("keypoints")
        if isinstance(keypoints, list) and len(keypoints) >= 2:
            x, y = keypoints[0], keypoints[1]
        else:
            bbox = raw.get("bbox")
            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                return None
            x = float(bbox[0]) + float(bbox[2]) / 2
            y = float(bbox[1]) + float(bbox[3]) / 2
        try:
            geometry = PointGeometry.model_validate({"x": x, "y": y})
        except ValueError as exc:
            raise ValidationFailed("A point needs numeric x and y", cause=str(exc)) from None
        return Annotation(label=label, kind=self.kind, geometry=geometry.model_dump_json())


POINT_TYPE = PointType()

__all__ = ["POINT_TYPE", "PointGeometry", "PointType"]
