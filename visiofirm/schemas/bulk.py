"""Wire contracts for bulk actions: one act on many images."""

from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, Field, JsonValue, model_validator

from visiofirm.domain import QueueKind, Stage
from visiofirm.schemas.base import Confidence, Schema
from visiofirm.schemas.filters import FilterNode

BulkAction = Literal[
    "assign",
    "status",
    "accept_predictions",
    "discard_predictions",
    "split",
    "tag",
    "flag",
    "export",
    "delete",
]


class BulkRequest(Schema):
    """Act on some selected images, or every image matching ``filter`` (all when absent)."""

    action: BulkAction
    images: list[str] | None = Field(
        default=None,
        max_length=200_000,
        description="Selected filenames. When given, only these are acted on; otherwise ``filter`` selects.",
    )
    filter: FilterNode | None = Field(
        default=None,
        description="Structured rules selecting the matching images (same tree as /images/page).",
    )
    queue: QueueKind | None = Field(
        default=None, description="Only what the caller's queue holds: annotate or review. See `/queue`."
    )
    # assign
    to: list[str] = Field(default_factory=list, max_length=200, description="Usernames to assign to.")
    kind: QueueKind = Field(default="annotate", description="assign: annotate or review.")
    split_evenly: bool = Field(
        default=False,
        validation_alias=AliasChoices("split_evenly", "assign_split"),
        description="assign: share the images out between the people.",
    )
    # status
    stage: Stage | None = Field(default=None, description="status: the workflow stage to set.")
    # accept/reject suggestions
    min_confidence: Confidence | None = Field(
        default=None,
        description="accept_predictions: only suggestions this sure, 0.5 when left out. "
        "discard_predictions: only those this sure, every one when left out.",
    )
    origin: str | None = Field(default=None, description="accepted/discarded suggestions of this origin.")
    classes: list[str] | None = Field(default=None, description="Only these classes.")
    # split
    split: str | None = Field(
        default=None,
        max_length=16,
        description="split: the split name to assign (train, val, test...); empty clears it.",
    )
    # tag
    field: str | None = Field(default=None, max_length=64, description="tag: item field key (default: tags).")
    value: JsonValue = Field(
        default=None, description="tag: the value (string or list of strings for a multi field)."
    )
    mode: Literal["set", "add", "remove"] = Field(default="set", description="tag: how to change the value.")
    # flag
    reason: str = Field(default="Flagged in bulk", max_length=2000)
    # export
    format: str | None = Field(default=None, description="export: a format or VISIOFIRM_JSONL/PARQUET.")
    tasks: dict[str, str] | None = Field(default=None, description="export: format per task key.")
    split_choices: list[str] | None = Field(default=None)
    split_ratios: dict[str, float] | None = Field(default=None)
    ref: str | None = Field(default=None)
    extract_frames: bool = False
    semantic: bool = False
    unannotated: bool = Field(
        default=False, description="export: also the images that nobody annotated, without labels."
    )

    @model_validator(mode="after")
    def _required_arguments(self) -> BulkRequest:
        if self.images is not None and (self.filter is not None or self.queue is not None):
            raise ValueError("give images, or a filter or queue that selects them, not both")
        if self.action == "status" and self.stage is None:
            raise ValueError("status needs stage")
        if self.action == "split" and self.split is None:
            raise ValueError("split needs the split name (or empty to clear)")
        if self.action == "tag" and self.value is None and self.mode != "remove":
            raise ValueError("tag needs value")
        if self.action == "export" and not self.format and not self.tasks:
            raise ValueError("export needs format, or a format per task")
        return self
