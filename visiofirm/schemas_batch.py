"""Wire contracts for writing many images' annotations in one request (the SDK's ``project.batch()``).
Re-exported by :mod:`visiofirm.schemas`."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from visiofirm.schemas import AnnotationIn, Schema

MAX_BATCH_IMAGES = 500


class AnnotationBatch(Schema):
    annotations: dict[str, list[AnnotationIn]] = Field(
        default_factory=dict, description="Image filename to the annotations that replace its own."
    )
    predictions: dict[str, list[AnnotationIn]] = Field(
        default_factory=dict,
        description="Image filename to the predictions that replace its earlier ones; annotations stay.",
    )
    mark_reviewed: bool = Field(default=True, description="Mark the images given annotations as reviewed.")
    origin: str | None = Field(
        default=None, max_length=64, description="Provenance of the predictions; defaults to the caller."
    )

    draft: bool = Field(
        default=False,
        description="Keep work in progress without accepting anything: annotations sent with a confidence "
        "stay model proposals, and the images are not marked reviewed. Predictions left out are dropped.",
    )
    if_match: dict[str, str] = Field(
        default_factory=dict,
        description="Image filename to the ETag it was read with: nothing is written if one changed since.",
    )
    ref: str | None = Field(default=None, description="Write the annotations to this branch instead of main.")

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        images = self.annotations.keys() | self.predictions.keys()
        if not 0 < len(images) <= MAX_BATCH_IMAGES:
            raise ValueError(f"A batch holds 1 to {MAX_BATCH_IMAGES} images, not {len(images)}")
        if self.if_match.keys() - images:
            raise ValueError("if_match names images the batch does not write")
        return self


class BatchSaved(Schema):
    images: int = Field(description="Images written.")
    annotations: int = Field(description="Annotations written.")
    predictions: int = Field(description="Predictions written.")


__all__ = ["MAX_BATCH_IMAGES", "AnnotationBatch", "BatchSaved"]
