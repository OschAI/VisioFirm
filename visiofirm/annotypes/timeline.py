"""Video timeline types: ``event`` (a moment) and ``segment`` (a time span).

Timeline items are stored in ``timeline_item`` by frame, each with a label
(class) and the label class's attributes; they are written and read through
``GET/PUT /projects/{name}/items/{id}/response`` and exported in frames and
seconds. The types are registered so a project's task can be an event or
segment task and the type picker lists them for video projects.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from visiofirm.annotypes.base import Agreement, NoOptions, Scope, TaskExporter
from visiofirm.domain import Annotation, AnnotationKind, BBox, Media
from visiofirm.errors import ValidationFailed

if TYPE_CHECKING:
    from visiofirm.schemas.annotations import AnnotationIn

_VIDEO: frozenset[Media] = frozenset({"video"})


class EventGeometry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frame: int = Field(ge=0, description="Frame number, from 0.")


class SegmentGeometry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frame: int = Field(ge=0, description="First frame, from 0.")
    end_frame: int = Field(gt=0, description="End frame (exclusive), greater than frame.")

    @model_validator(mode="after")
    def _span(self) -> SegmentGeometry:
        if self.end_frame <= self.frame:
            raise ValueError("A segment's end_frame must be greater than frame")
        return self


def _geometry_json(annotation: Annotation) -> Mapping[str, JsonValue]:
    try:
        raw = json.loads(annotation.geometry or "{}")
    except json.JSONDecodeError:
        return {}
    return raw if isinstance(raw, dict) else {}


def _span(annotation: Annotation) -> tuple[float, float] | None:
    found = _geometry_json(annotation)
    start, end = found.get("frame"), found.get("end_frame")
    if isinstance(start, int | float) and isinstance(end, int | float):
        return start, end
    return None


def _event_agreement(a: Annotation, b: Annotation) -> float:
    fa = _geometry_json(a).get("frame", -1)
    fb = _geometry_json(b).get("frame", -2)
    return 1.0 if fa == fb and a.label == b.label else 0.0


def _segment_iou(a: Annotation, b: Annotation) -> float:
    ours, theirs = _span(a), _span(b)
    if ours is None or theirs is None:
        return 0.0
    (a0, a1), (b0, b1) = ours, theirs
    overlap = max(0.0, min(a1, b1) - max(a0, b0))
    union = max(a1, b1) - min(a0, b0)
    score = overlap / union if union > 0 else 0.0
    return score if a.label == b.label else 0.0


class _TimelineType:
    key: str
    label: str
    geometry: type[BaseModel]
    agreement: Agreement | None
    version = 1
    media: frozenset[Media] = _VIDEO
    shares: frozenset[Media] = _VIDEO
    scope: Scope = "timeline"
    kind = AnnotationKind.GEOMETRY
    config: type[BaseModel] = NoOptions
    exporters: Mapping[str, TaskExporter] = {}
    importers: frozenset[str] = frozenset()
    preannotators: Sequence[str] = ()
    interpolates = False
    builtin = True

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        raise ValidationFailed(
            f"{self.label} tasks are written as timeline items, not canvas annotations",
            type=self.key,
        )

    def from_import(
        self, label: str, *, box: BBox | None, polygon: Sequence[float] | None, rotation: float
    ) -> Annotation | None:
        return None

    def geometry_of(self, annotation: Annotation) -> BaseModel:
        return self.geometry.model_validate_json(annotation.geometry or "{}")

    def extent(self, annotation: Annotation) -> BBox | None:
        return None


class EventType(_TimelineType):
    key = "event"
    label = "Event"
    icon = "fa-solid fa-flag"
    geometry: type[BaseModel] = EventGeometry

    def __init__(self) -> None:
        self.agreement = Agreement("time", _event_agreement)


class SegmentType(_TimelineType):
    key = "segment"
    label = "Segment"
    icon = "fa-solid fa-ruler-horizontal"
    geometry: type[BaseModel] = SegmentGeometry

    def __init__(self) -> None:
        self.agreement = Agreement("temporal_iou", _segment_iou)


EVENT_TYPE = EventType()
SEGMENT_TYPE = SegmentType()
TIMELINE_TYPES = (EVENT_TYPE, SEGMENT_TYPE)

__all__ = [
    "EVENT_TYPE",
    "EventGeometry",
    "EventType",
    "SEGMENT_TYPE",
    "SegmentGeometry",
    "SegmentType",
    "TIMELINE_TYPES",
]
