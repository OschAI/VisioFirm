"""Shared base for the registry types beyond the six built-in ones.

Keypoints, polylines and points store their geometry as JSON in the
``geometry`` column and read it back through their pydantic geometry model.
They share the image media, the per-task options of ``NoOptions`` and the
agreement hook the services ask for.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pydantic import BaseModel

from visiofirm.annotypes.agreement import iou
from visiofirm.annotypes.base import Agreement, NoOptions, Scope, TaskExporter
from visiofirm.domain import Annotation, AnnotationKind, BBox, Media

_IMAGE: frozenset[Media] = frozenset({"image"})


class ImageGeometryType:
    """What the image-space geometry types share."""

    version = 1
    config: type[BaseModel] = NoOptions
    scope: Scope = "object"
    media: frozenset[Media] = _IMAGE
    shares: frozenset[Media] = _IMAGE
    kind: AnnotationKind
    geometry: type[BaseModel]
    agreement: Agreement | None = Agreement("iou", iou)
    exporters: Mapping[str, TaskExporter] = {}
    importers: frozenset[str] = frozenset()
    preannotators: Sequence[str] = ()
    interpolates = False

    def geometry_of(self, annotation: Annotation) -> BaseModel:
        return self.geometry.model_validate_json(annotation.geometry or "{}")

    def extent(self, annotation: Annotation) -> BBox | None:
        return annotation.box

    def from_import(
        self, label: str, *, box: BBox | None, polygon: Sequence[float] | None, rotation: float
    ) -> Annotation | None:
        return None
