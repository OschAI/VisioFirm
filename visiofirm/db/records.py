"""What the database layer answers with, where no type of ``domain`` says it."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy.engine import RowMapping

from visiofirm.db.filters.tree import Rule
from visiofirm.db.workflow import Holder, QueueScope
from visiofirm.domain import SetupType, Stage


@dataclass(frozen=True, slots=True)
class ProjectInfo:
    name: str
    description: str
    setup_type: SetupType
    created_at: str
    annotation_style: dict[str, object] | None = None


def project_info(row: RowMapping, *, with_style: bool = True) -> ProjectInfo:
    """What a row of ``project`` says; ``with_style=False`` leaves its style unread, for a list of projects."""
    style: dict[str, object] | None = None
    if with_style and row["annotation_style"]:
        try:
            style = json.loads(row["annotation_style"])
        except json.JSONDecodeError:
            style = None
    created = row["created_at"]
    return ProjectInfo(
        name=row["name"],
        description=row["description"],
        setup_type=SetupType(row["setup_type"]),
        # Timestamps reach the API as strings; the drivers return datetimes.
        created_at=created.isoformat() if isinstance(created, datetime) else str(created or ""),
        annotation_style=style,
    )


@dataclass(frozen=True, slots=True)
class VideoTimes:
    """What is stored of a video's times, in seconds: none where its rate tells them.

    ``of_pictures`` is None until the pictures in the file were measured, and ``begins_at``, when the first one
    that is not damaged is shown, until that was.
    """

    of_frames: Sequence[float]
    of_pictures: Sequence[float] | None
    begins_at: float | None


@dataclass(frozen=True, slots=True)
class DepthRecord:
    """Where one image's depth map lives and how to read it back as metres."""

    image_id: int
    path: str
    model: str
    min_depth: float
    max_depth: float
    width: int
    height: int
    # What the backend inferred about the camera, in pixels; None when it
    # inferred nothing and the viewer must assume a field of view.
    fx: float | None = None
    fy: float | None = None
    cx: float | None = None
    cy: float | None = None


@dataclass(frozen=True, slots=True)
class TrackFrameRow:
    """One annotation row of a track on one frame."""

    annotation_id: int
    image_id: int
    frame_number: int
    is_prediction: bool
    attributes: str | None
    archived: bool  # its task is


@dataclass(frozen=True, slots=True)
class ImageStatus:
    """One row of the annotation grid."""

    image_id: int
    path: str
    annotated: bool
    predicted: bool
    reviewed: bool
    reviewer_id: int | None


# The browser's three buckets: done (annotated or reviewed), predictions
# waiting for review, and untouched.
ImageStatusName = Literal["done", "pre_annotated", "unannotated"]


@dataclass(frozen=True, slots=True)
class ImageFilter:
    """What the image browser narrows a project to. ``None`` means "do not filter"."""

    annotated: bool | None = None
    predicted: bool | None = None
    reviewed: bool | None = None
    has_class: str | None = None
    min_confidence: float | None = None
    max_confidence: float | None = None
    min_boxes: int | None = None
    max_boxes: int | None = None
    flagged: bool | None = None
    origin: str | None = None
    search: str | None = None
    # OCR: images carrying a transcription (annotation or prediction) with this text.
    text: str | None = None
    status: ImageStatusName | None = None
    stage: Stage | None = None
    # One person's queue: what the "My queue" view and the Next button serve.
    queue: QueueScope | None = None
    # Attribute filters (``attr.<key>=value``), as (key, text) pairs.
    attrs: tuple[tuple[str, str], ...] = ()
    # Custom column filters (``col.<key>=value``), all of which hold.
    columns: tuple[Rule, ...] = ()
    # A dataset split name (train, val, test...).
    split: str | None = None
    # The structured filter tree (``filter=`` JSON): class, attribute, tag,
    # annotator, reviewer, status, confidence, agreement, comments, size,
    # origin, updated, similarity and nested AND/OR/NOT groups.
    rules: Rule | None = None


ImageOrder = Literal["id", "-id", "name", "-name"] | str


SetStatus = Literal["draft", "submitted"]


@dataclass(frozen=True, slots=True)
class SetOwner:
    """One person's annotation set on an image, as the browser lists it."""

    user_id: int
    status: SetStatus


@dataclass(frozen=True, slots=True)
class AnnotationSetRecord:
    """One person's own annotation of one image."""

    set_id: int
    image_id: int
    owner_id: int
    owner_name: str
    status: SetStatus
    objects: int
    updated_at: datetime
    submitted_at: datetime | None


@dataclass(frozen=True, slots=True)
class ImageRow:
    """One image as the browser lists it: geometry, status, and what its columns show."""

    image_id: int
    path: str
    width: int
    height: int
    annotated: bool
    predicted: bool
    reviewed: bool
    reviewer_id: int | None
    objects: int = 0
    predictions: int = 0
    max_confidence: float | None = None
    # The model or agent behind the image's predictions (or the ones accepted
    # from it): an ``origin`` such as "model:yolo11n" or "agent:<session>".
    pre_annotator: str | None = None
    classes: tuple[str, ...] = ()
    # OCR: the transcriptions joined in reading order; None when the image has none.
    text: str | None = None
    updated_at: datetime | None = None
    open_flags: int = 0
    # Who annotated the image on their own, and whether they submitted.
    annotators: tuple[SetOwner, ...] = ()
    open_comments: int = 0
    agreement: float | None = None
    agreement_ai: float | None = None
    stage: Stage = "new"
    # Open tasks on the image, and who has it open now.
    assignees: tuple[Holder, ...] = ()
    claims: tuple[Holder, ...] = ()
    # Issue threads still open; with the open flags, the image's open issues.
    open_issue_threads: int = 0
    # The sort value of the last sort (custom column, updated, confidence...), for the page cursor.
    sort_value: float | str | int | None = None
    # Lowest prediction confidence, and how unsure predictions are on average (0..1).
    min_confidence: float | None = None
    uncertainty: float | None = None
    # The split assigned in bulk; None when unassigned.
    split: str | None = None


@dataclass(frozen=True, slots=True)
class TextRow:
    """One transcription matched by a project's text search."""

    image_path: str
    image_id: int
    annotation_id: int
    text: str
    label: str
    reading_order: int | None
    confidence: float | None
    origin: str | None
    task_id: int | None


@dataclass(frozen=True, slots=True)
class ImageCounts:
    total: int
    done: int
    pre_annotated: int
    unannotated: int


@dataclass(frozen=True, slots=True)
class ProjectTotals:
    images: int
    annotated: int
    reviewed: int


@dataclass(frozen=True, slots=True)
class ProjectStatistics:
    total_images: int
    annotated_images: int
    reviewed_images: int
    class_distribution: dict[str, int]
    annotations_per_image: list[int]

    @property
    def non_annotated_images(self) -> int:
        return max(0, self.total_images - self.annotated_images)
