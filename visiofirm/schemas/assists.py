"""Wire contracts for what helps on the way: detection on one image, flags, similarity, the guide and undo."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from visiofirm.config import DevicePreference
from visiofirm.schemas.annotations import AnnotationOut
from visiofirm.schemas.base import BOX_THRESHOLD, Confidence, Schema


class DetectRequest(Schema):
    prompt: str | None = Field(
        default=None, description="Free text, comma-separated phrases; results are labelled with the phrase."
    )
    classes: list[str] | None = Field(default=None, description="Project classes to look for (default: all).")
    prompt_map: dict[str, str] | None = Field(
        default=None, description="Phrase per class, e.g. {'worker': 'person wearing a hard hat'}."
    )
    mode: Literal["zero-shot", "custom-model", "clip"] = "zero-shot"
    model: str = "tiny"
    box_threshold: Confidence = BOX_THRESHOLD
    device: DevicePreference = "auto"
    save_as_predictions: bool = Field(
        default=False,
        description="Also store the results as suggestions (replacing this image's earlier ones).",
    )


class DetectOut(Schema):
    image: str
    detections: list[AnnotationOut]
    saved: int = 0


class FlagIn(Schema):
    reason: str = Field(min_length=1, max_length=2000)
    annotation_id: int | None = None


class FlagOut(Schema):
    id: int
    image_id: int
    image: str | None = None
    annotation_id: int | None
    reason: str
    origin: str | None
    created_by: int | None
    created_at: str
    resolved_at: str | None = None
    resolved_by: int | None = None
    resolution: str | None = None


class FlagResolve(Schema):
    resolution: str = ""


class SimilarityQuery(Schema):
    image: str | None = Field(default=None, description="Find images like this file.")
    text: str | None = Field(default=None, description="Find images matching this description.")
    k: int = Field(default=10, ge=1, le=500)


class SimilarImage(Schema):
    image: str
    image_id: int
    score: float
    project: str | None = None


class LabelingGuide(Schema):
    guide: str = Field(max_length=200_000)


class GuideOut(Schema):
    """The labelling guide, and whether you have read this version of it."""

    guide: str
    version: int | None = Field(
        default=None, description="Counts the guide's changes; null before the first."
    )
    updated_at: str | None = None
    updated_by: str | None = None
    acknowledged: bool = False
    acknowledged_at: str | None = None
    required: bool = Field(
        default=False,
        description="You must have read this version before you annotate: a plugin's rule.",
    )
    acknowledged_version: int | None = Field(
        default=None, description="The latest version you read; older than `version` when it changed since."
    )


class GuideAck(Schema):
    version: int | None = Field(
        default=None,
        description="The version you read; refused (409) when the guide changed since. Omit for the latest.",
    )


class UndoRequest(Schema):
    dry_run: bool = False
    force: bool = Field(default=False, description="Also restore images a person edited after the agent.")


class UndoResult(Schema):
    dry_run: bool
    restored: list[int]
    skipped_human_edited: list[int]
    objects_without_track: int = Field(
        default=0,
        description="Objects of a video brought back without their track, which is of another class by now. "
        "Not counted in a dry run.",
    )
    tracks_without_values: list[int] = Field(
        default=[],
        description="Tracks that were gone and are there again, but without the values they had. "
        "Not listed in a dry run.",
    )
