"""Points: one x, y location, ``{"x": x, "y": y}``."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from visiofirm.annotypes.extended import ImageGeometryType, lazy_exporter, mapping_value
from visiofirm.domain import Annotation, AnnotationKind, BBox, Media
from visiofirm.errors import ValidationFailed, validation_detail
from visiofirm.utils.formats import CVAT_XML, LABEL_STUDIO, LABELME, format_exporter

if TYPE_CHECKING:  # pragma: no cover - typing only
    from visiofirm.schemas import AnnotationIn


class PointGeometry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float


def _raw_xy(item: object) -> tuple[object, object]:
    points = getattr(item, "points", None)
    if points:
        first = points[0]
        if isinstance(first, Mapping):
            return first.get("x"), first.get("y")
        if isinstance(first, (list, tuple)) and len(first) >= 2:
            return first[0], first[1]
    geometry = mapping_value(getattr(item, "geometry", None))
    if geometry is not None and "x" in geometry and "y" in geometry:
        return geometry.get("x"), geometry.get("y")
    x, y = getattr(item, "x", None), getattr(item, "y", None)
    if x is not None and y is not None:
        return x, y
    raise ValidationFailed("A point needs geometry {x, y}")


class PointType(ImageGeometryType):
    key = "point"
    label = "Point"
    icon = "fa-solid fa-location-dot"
    kind = AnnotationKind.POINT
    geometry = PointGeometry
    importers = frozenset({"COCO", CVAT_XML, LABEL_STUDIO, LABELME})
    exporters = {
        "COCO": lazy_exporter("generate_coco_export"),
        "CSV": lazy_exporter("generate_csv_export"),
        CVAT_XML: format_exporter(CVAT_XML),
        LABEL_STUDIO: format_exporter(LABEL_STUDIO),
        LABELME: format_exporter(LABELME),
    }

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


def point_of(annotation: Annotation) -> tuple[float, float]:
    try:
        stored = json.loads(annotation.geometry or "{}")
    except json.JSONDecodeError:
        return 0.0, 0.0
    if not isinstance(stored, dict):
        return 0.0, 0.0
    try:
        return float(stored.get("x", 0.0)), float(stored.get("y", 0.0))
    except (TypeError, ValueError):
        return 0.0, 0.0


POINT_TYPE = PointType()

__all__ = ["POINT_TYPE", "PointGeometry", "PointType", "point_of"]
