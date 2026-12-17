"""Polylines: an open line through two or more points, ``{"points": [[x, y], ...]}``."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, field_validator

from visiofirm.annotypes.extended import ImageGeometryType, derived_bbox, lazy_exporter, mapping_value
from visiofirm.domain import Annotation, AnnotationKind, Media
from visiofirm.errors import ValidationFailed, validation_detail
from visiofirm.utils.formats import CVAT_XML, LABEL_STUDIO, LABELME, format_exporter

if TYPE_CHECKING:  # pragma: no cover - typing only
    from visiofirm.schemas import AnnotationIn


class PolylineGeometry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[tuple[float, float]] = Field(
        min_length=2, max_length=10_000, description="[[x, y], ...] in pixels, open (not closed)."
    )

    @field_validator("points", mode="before")
    @classmethod
    def _pairs(cls, value: object) -> object:
        if not isinstance(value, (list, tuple)):
            return value
        out = []
        for raw in value:
            if isinstance(raw, Mapping):
                out.append((raw.get("x"), raw.get("y")))
            elif isinstance(raw, (list, tuple)) and len(raw) >= 2:
                out.append((raw[0], raw[1]))
            else:
                raise ValueError("Each polyline point is [x, y]")
        return out


def _raw_points(item: object) -> list[object]:
    points = getattr(item, "points", None)
    if points:
        return list(points)
    geometry = mapping_value(getattr(item, "geometry", None))
    if geometry is not None and isinstance(geometry.get("points"), (list, tuple)):
        return list(geometry["points"])  # type: ignore[arg-type]
    return []


class PolylineType(ImageGeometryType):
    key = "polyline"
    label = "Polyline"
    icon = "fa-solid fa-route"
    kind = AnnotationKind.POLYLINE
    geometry = PolylineGeometry
    importers = frozenset({"COCO", CVAT_XML, LABEL_STUDIO, LABELME})
    exporters = {
        "COCO": lazy_exporter("generate_coco_export"),
        "CSV": lazy_exporter("generate_csv_export"),
        CVAT_XML: format_exporter(CVAT_XML),
        LABEL_STUDIO: format_exporter(LABEL_STUDIO),
        LABELME: format_exporter(LABELME),
    }

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        try:
            geometry = PolylineGeometry.model_validate({"points": _raw_points(item)})
        except ValueError as exc:
            raise ValidationFailed(
                "A polyline needs at least two [x, y] points", errors=validation_detail(exc)
            ) from None
        return Annotation(
            label=item.label,
            kind=self.kind,
            box=derived_bbox([tuple(p) for p in geometry.points]),
            geometry=geometry.model_dump_json(),
            confidence=item.confidence,
            origin=item.origin if item.confidence is not None else None,
        )

    def from_coco(self, label: str, raw: Mapping[str, object]) -> Annotation | None:
        segmentation = raw.get("segmentation")
        if not isinstance(segmentation, list) or not segmentation:
            return None
        first = segmentation[0]
        flat: object = first if isinstance(first, list) else segmentation
        if not isinstance(flat, (list, tuple)) or len(flat) < 4 or len(flat) % 2:
            raise ValidationFailed("A COCO polyline needs an even list of coordinates")
        points = [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]
        geometry = PolylineGeometry.model_validate({"points": points})
        return Annotation(
            label=label,
            kind=self.kind,
            box=derived_bbox([tuple(p) for p in geometry.points]),
            geometry=geometry.model_dump_json(),
        )


def points_of(annotation: Annotation) -> list[tuple[float, float]]:
    try:
        stored = json.loads(annotation.geometry or "{}")
    except json.JSONDecodeError:
        return []
    raw: Sequence[object] = stored.get("points", []) if isinstance(stored, dict) else []
    out: list[tuple[float, float]] = []
    for point in raw:
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            out.append((float(point[0]), float(point[1])))
    return out


POLYLINE_TYPE = PolylineType()

__all__ = ["POLYLINE_TYPE", "PolylineGeometry", "PolylineType", "points_of"]
