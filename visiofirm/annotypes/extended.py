"""Shared base for the registry types beyond the six built-in ones.

Keypoints, polylines and points store their geometry as JSON in the
``geometry`` column and read it back through their pydantic geometry model.
They share the image media, the per-task options of ``NoOptions`` and the
agreement hook the services ask for.
"""

from __future__ import annotations

from collections.abc import Mapping
from io import BytesIO
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from visiofirm.annotypes.base import Agreement, ExportJob, NoOptions, TaskExporter
from visiofirm.domain import Annotation, AnnotationKind, BBox, Media

if TYPE_CHECKING:  # pragma: no cover
    pass

_IMAGE: frozenset[Media] = frozenset({"image"})
_VIDEO: frozenset[Media] = frozenset({"video"})


def _iou(a: Annotation, b: Annotation) -> float:
    from visiofirm.services.agreement import iou

    return iou(a, b)


def lazy_exporter(writer: str) -> TaskExporter:
    """An image exporter looked up in ``visiofirm.utils.export_utils`` when first used."""

    def write(job: ExportJob) -> BytesIO:
        from importlib import import_module

        from visiofirm.utils import export_utils

        found = getattr(import_module(export_utils.__name__), writer)
        return found(job.repo, dict(job.splits or {}))

    return TaskExporter(media=_IMAGE, write=write)


def lazy_video_exporter(name: str, *, polygons: bool = False) -> TaskExporter:
    """A video exporter looked up in ``visiofirm.utils.video_export_utils`` when first used."""

    def write(job: ExportJob) -> BytesIO:
        from visiofirm.utils import video_export_utils as writers

        options = writers.ExportOptions(job.extract_frames, job.semantic, polygons=polygons)
        return writers.WRITERS[name](job.repo, list(job.videos or []), options)

    return TaskExporter(media=_VIDEO, write=write)


class ImageGeometryType:
    """What the image-space geometry types share."""

    version = 1
    config: type[BaseModel] = NoOptions
    scope = "object"
    media: frozenset[Media] = _IMAGE
    shares: frozenset[Media] = _IMAGE
    kind: AnnotationKind
    geometry: type[BaseModel]
    agreement: Agreement | None = Agreement("iou", _iou)
    exporters: Mapping[str, TaskExporter] = {}
    importers: frozenset[str] = frozenset()
    preannotators = ()
    interpolates = False

    def geometry_of(self, annotation: Annotation) -> BaseModel:
        return self.geometry.model_validate_json(annotation.geometry or "{}")

    def extent(self, annotation: Annotation) -> BBox | None:
        return annotation.box

    def from_import(
        self, label: str, *, box: BBox | None, polygon: list[float] | None, rotation: float
    ) -> Annotation | None:
        return None


def derived_bbox(points: list[tuple[float, ...]]) -> BBox | None:
    """The box around placed points; a single point or a straight line gets a 1 px side."""
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    width = max(1.0, max_x - min_x)
    height = max(1.0, max_y - min_y)
    return BBox(min_x, min_y, width, height)


def normalise_point(raw: object) -> tuple[float, float, int]:
    """``[x, y, v]`` (or ``{x, y, v}``) to a float pair and a visibility of 0, 1 or 2."""
    if isinstance(raw, Mapping):
        x, y, v = raw.get("x"), raw.get("y"), raw.get("v", 2)
    elif isinstance(raw, (list, tuple)) and len(raw) >= 2:
        x, y = raw[0], raw[1]
        v = raw[2] if len(raw) >= 3 else 2
    else:
        raise ValueError("Each keypoint is [x, y, v]")
    if isinstance(x, bool) or isinstance(y, bool) or isinstance(v, bool):
        raise ValueError("Keypoint coordinates and visibility must be numbers")
    try:
        fx, fy, fv = float(x), float(y), float(v)
    except (TypeError, ValueError):
        raise ValueError("Keypoint coordinates and visibility must be numbers") from None
    if fv not in (0.0, 1.0, 2.0):
        raise ValueError("Keypoint visibility is 0 (not labelled), 1 (occluded) or 2 (visible)")
    return fx, fy, int(fv)


def mapping_value(value: Any) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None
