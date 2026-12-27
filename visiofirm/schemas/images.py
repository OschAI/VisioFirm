"""Wire contracts for a project's media: the image browser's pages, counts and view, videos and frames."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from visiofirm.domain import QueueKind, Stage
from visiofirm.schemas.base import Schema


class SetAnnotator(Schema):
    """Who annotated an image on their own, as the browser's Annotators column shows them."""

    user_id: int
    initials: str | None
    status: Literal["draft", "submitted"]


class TaskHolder(Schema):
    """Someone on an image: assigned to it, or with it open."""

    user_id: int
    name: str
    initials: str | None
    kind: QueueKind | None = Field(default=None, description="An assignment's task: annotate or review.")
    since: str | None = Field(default=None, description="A claim's last heartbeat.")


class ColumnValueOut(Schema):
    """One custom column's materialised value on an item."""

    num: float | None = Field(
        default=None, description="Sortable/filterable number; null for text-only values."
    )
    text: str | None = Field(default=None, description="Display text.")


class ImageOut(Schema):
    id: int
    filename: str
    url: str
    thumbnail: str = Field(default="", description="A small cached WebP preview, for grids.")
    width: int
    height: int
    annotated: bool = False
    predicted: bool = False
    reviewed: bool = False
    annotator: str | None = Field(default=None, description="Initials of whoever approved the image.")
    objects: int = Field(default=0, description="Human annotations.")
    predictions: int = Field(default=0, description="Suggestions waiting for review.")
    max_confidence: float | None = None
    min_confidence: float | None = Field(
        default=None, description="Lowest confidence among the image's suggestions."
    )
    uncertainty: float | None = Field(
        default=None,
        description="How unsure the suggestions are on average, 0..1 (highest at confidence 0.5); null when none.",
    )
    pre_annotator: str | None = Field(
        default=None, description="Origin of the model or agent output on the image, e.g. 'model:yolo11n'."
    )
    classes: list[str] = Field(default_factory=list, description="Labels present, sorted.")
    updated_at: str | None = None
    open_flags: int = 0
    annotators: list[SetAnnotator] = Field(
        default_factory=list, description="People who annotated the image on their own, oldest first."
    )
    open_comments: int = Field(default=0, description="Comment threads not resolved yet.")
    agreement: float | None = Field(
        default=None, description="How far the annotators agree, 0..1; null until two of them submitted."
    )
    agreement_ai: float | None = Field(
        default=None, description="The same with the suggestions counted as one more annotator."
    )
    stage: Stage = Field(
        default="new",
        description="Where the image stands: new, in_progress, submitted, in_review, rework, done.",
    )
    assignees: list[TaskHolder] = Field(default_factory=list, description="Open tasks on the image.")
    claims: list[TaskHolder] = Field(
        default_factory=list, description="Who has the image open now (a soft claim, never a lock)."
    )
    open_issues: int = Field(default=0, description="Open issues, the agents' review flags included.")
    transcription: str | None = Field(
        default=None, description="OCR: the image's transcription in reading order, joined by newlines."
    )
    columns: dict[str, ColumnValueOut] = Field(
        default_factory=dict,
        description="Values of the project's custom columns, keyed by column key.",
    )
    fields: dict[str, JsonValue] = Field(
        default_factory=dict, description="The final answers to the project's item fields, such as its tags."
    )
    split: str | None = Field(
        default=None,
        description="Dataset split assigned in bulk (train, val, test...); null when unassigned.",
    )


class GridView(Schema):
    """How one person lays out one project's image browser. Saving one keeps the fields left out."""

    columns: list[str] = Field(
        default_factory=list, max_length=40, description="Shown columns, in order; empty means the default."
    )
    per_row: int | None = Field(
        default=None, ge=2, le=12, description="Cards per row; null follows the thumbnail-size preference."
    )
    filter: JsonValue | None = Field(
        default=None, description="The saved structured filter tree (same shape as the filter= parameter)."
    )
    sort: str | None = Field(
        default=None, description="The saved sort order (updated, -confidence, col:<key>...)"
    )


class ImagePage(Schema):
    """One page of the image browser."""

    items: list[ImageOut]
    next_cursor: str | None = Field(
        default=None, description="Pass as ``after`` for the next page; null on the last page."
    )


class ImageCountsOut(Schema):
    total: int
    done: int = Field(description="Annotated or reviewed.")
    pre_annotated: int = Field(description="Suggestions waiting for review, nothing else.")
    unannotated: int
    matching: int = Field(description="Images matching the filters of this request.")


class ImagePosition(Schema):
    index: int | None = Field(description="Zero-based position in the filtered, sorted list; null if absent.")


class VideoOut(Schema):
    id: int
    name: str
    url: str
    duration: float
    fps: float
    frame_count: int
    width: int
    height: int
    empty_frame_etag: str | None = Field(
        default=None,
        description="The tag of a frame that has no annotation yet: send it as If-Match with the first ones.",
    )
    frames_at_once: int | None = Field(
        default=None,
        description="How many frames one ``PUT .../videos/{video_id}/annotations`` holds at most.",
    )


class FrameOut(Schema):
    frame_number: int
    timestamp: float = Field(description="When the frame begins, in seconds from the video's first picture.")
    seek_to: float = Field(
        description="Go here to see the frame's picture, in seconds from the video's first one."
    )
    subsampled: bool
    reviewed: bool = Field(default=False, description="The annotation of the frame was approved.")
    beginning_is_damaged: bool = Field(
        default=False,
        description="The video's first pictures cannot be shown. A player may then count from the first that can: "
        "take the frames' pictures from the server.",
    )


class DeleteImagesRequest(Schema):
    images: list[str] = Field(min_length=1)
    dry_run: bool = Field(default=False, description="Count what would be deleted; change nothing.")
