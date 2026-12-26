"""Wire contracts for writing many images' annotations in one request (the SDK's ``project.batch()``).
Re-exported by :mod:`visiofirm.schemas`."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from visiofirm.domain import Stage
from visiofirm.schemas.annotations import AnnotationIn
from visiofirm.schemas.base import Schema

MAX_BATCH_IMAGES = 500


class AnnotationBatch(Schema):
    annotations: dict[str, list[AnnotationIn]] = Field(
        default_factory=dict, description="Image filename to the annotations that replace its own."
    )
    predictions: dict[str, list[AnnotationIn]] = Field(
        default_factory=dict,
        description="Image filename to the suggestions that replace its earlier ones; annotations stay.",
    )
    mark_reviewed: bool = Field(default=True, description="Mark the images given annotations as reviewed.")
    origin: str | None = Field(
        default=None, max_length=64, description="Provenance of the suggestions; defaults to the caller."
    )

    draft: bool = Field(
        default=False,
        description="Keep work in progress without accepting anything: annotations sent with a confidence "
        "stay suggestions, and the images are not marked reviewed. Suggestions left out are dropped.",
    )
    if_match: dict[str, str] = Field(
        default_factory=dict,
        description="Image filename to the ETag it was read with: nothing is written if one changed since.",
    )
    stage: dict[str, Stage] = Field(
        default_factory=dict,
        description="Image filename to the stage it was read at: an approval sent twice then does not "
        "accept its own submission.",
    )
    ref: str | None = Field(default=None, description="Write the annotations to this branch instead of main.")

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        images = self.annotations.keys() | self.predictions.keys()
        if not 0 < len(images) <= MAX_BATCH_IMAGES:
            raise ValueError(f"A batch holds 1 to {MAX_BATCH_IMAGES} images, not {len(images)}")
        if self.if_match.keys() - images:
            raise ValueError("if_match names images the batch does not write")
        if self.stage.keys() - self.annotations.keys():
            raise ValueError("stage names images the batch gives no annotations")
        return self


class BatchSaved(Schema):
    images: int = Field(description="Images written.")
    annotations: int = Field(description="Annotations written.")
    predictions: int = Field(description="Suggestions written.")


__all__ = ["MAX_BATCH_IMAGES", "AnnotationBatch", "BatchSaved"]
