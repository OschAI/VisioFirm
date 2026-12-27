"""Wire contracts for annotation sets: each person's own pass on an image, its history, and how passes compare."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from visiofirm.schemas.annotations import AnnotationIn, AnnotationOut
from visiofirm.schemas.base import Schema


class AnnotationSetOut(Schema):
    """One person's own annotation of one image."""

    id: int
    owner_id: int
    owner: str = Field(description="The annotator's full name.")
    initials: str | None
    status: Literal["draft", "submitted"] = Field(
        description="draft: still being worked on. submitted: done, and counted in the agreement."
    )
    objects: int
    updated_at: str
    submitted_at: str | None
    mine: bool = Field(description="The set belongs to the caller.")
    hidden: bool = Field(
        description="Blind mode keeps its objects from the caller until they submit their own set."
    )


class AnnotationSets(Schema):
    """An image's annotation sets, and what the caller may do with them."""

    sets: list[AnnotationSetOut]
    blind: bool = Field(description="Annotators see no one else's set before submitting their own.")
    can_review: bool = Field(description="The caller may merge the sets into the final annotation.")


SaveAction = Literal[
    "started",
    "draft",
    "submitted",
    "approved",
    "returned",
    "accepted",
    "edited",
    "imported",
    "merged",
    "restored",
]


class SavedAnnotation(Schema):
    """One change of an image: of its final annotation, or of a person's own set."""

    id: int
    action: SaveAction = Field(
        description="started: a set was begun. draft: saved to go on later. submitted: done, waiting or "
        "counted. approved: the image is annotated. returned: a reviewer sent it back. accepted: suggestions "
        "became annotations. edited: objects were changed or deleted one by one, or many at once. imported: they "
        "came with a file. merged: a branch was merged. restored: an assistant's changes were undone."
    )
    set_id: int | None = Field(description="The annotation set saved; null for the final annotation.")
    owner: str | None = Field(description="Whose set it is; null for the final annotation.")
    user: str | None = Field(description="Who saved it; null when the account is gone.")
    initials: str | None
    agent: bool = Field(description="An assistant or a service saved it for them.")
    mine: bool
    hidden: bool = Field(description="Blind mode keeps that set from the caller.")
    objects: int
    saved_at: str


class ImageHistory(Schema):
    saves: list[SavedAnnotation] = Field(description="Newest first.")


SetStart = Literal["blank", "predictions", "final"]


class AnnotationSetCreate(Schema):
    start: SetStart = Field(
        default="blank",
        description="blank: an empty set. predictions: the image's suggestions, to correct. "
        "final: a copy of the final annotation.",
    )


class AnnotationSetSave(Schema):
    annotations: list[AnnotationIn] = Field(default_factory=list)
    submit: bool = Field(
        default=False, description="Mark the set done, so it counts in the agreement; false keeps it a draft."
    )


class AnnotationSetPage(Schema):
    set: AnnotationSetOut
    annotations: list[AnnotationOut]


class CompareParticipant(Schema):
    key: str = Field(description="'set:<id>' for a person's set, 'final' or 'ai'.")
    name: str
    initials: str | None = None


class CompareObject(Schema):
    """One object as the participants drew it, matched by overlap."""

    state: Literal["agreed", "conflict", "missing"] = Field(
        description="agreed: everyone drew it with one label. conflict: the labels differ. "
        "missing: someone did not draw it."
    )
    label: str = Field(description="The label most participants gave it.")
    iou: float = Field(description="The smallest overlap between a member and the first one drawn.")
    cer: float | None = Field(
        default=None,
        description="OCR: the largest pairwise character error rate between the members' transcriptions.",
    )
    members: dict[str, AnnotationOut] = Field(description="Each participant's shape, by participant key.")
    merged: AnnotationOut = Field(description="What to keep: boxes averaged over the winning label's voters.")


class PairAgreement(Schema):
    a: str
    b: str
    f1: float


class FieldComparison(Schema):
    """How the participants' values for one field agree."""

    field: str
    type: str
    weight: float = 1.0
    values: dict[str, JsonValue] = Field(
        default_factory=dict, description="Each participant's value, by key."
    )
    agreement: float | None = Field(default=None, description="Mean pairwise score, 0..1.")
    merged: JsonValue = Field(
        default=None, description="What most participants answered; null when no answer has a majority."
    )


class TaskAgreement(Schema):
    task: str
    metric: str | None = None
    weight: float = 1.0
    agreement: float | None = None


class Comparison(Schema):
    """An image's annotations side by side, object by object."""

    participants: list[CompareParticipant]
    objects: list[CompareObject]
    pairwise: list[PairAgreement]
    agreement: float | None = Field(description="Mean pairwise F1 between the people; null under two.")
    agreement_ai: float | None = Field(description="The same with the suggestions as one more participant.")
    fields: list[FieldComparison] = Field(
        default_factory=list, description="Field-by-field values and agreement for the item's fields."
    )
    tasks: list[TaskAgreement] = Field(
        default_factory=list, description="Per-task agreement, with each task's agreement weight."
    )
