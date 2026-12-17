"""Wire contracts for the data manager and analytics: filter trees, bulk actions,
time tracking and project analytics. Re-exported by :mod:`visiofirm.schemas`."""

from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, Field, JsonValue, model_validator

from visiofirm.days import TZ_HELP
from visiofirm.domain import QueueKind, Stage
from visiofirm.schemas import Schema

# --------------------------------------------------------------- filter trees
FilterOp = Literal[
    "eq",
    "ne",
    "in",
    "not_in",
    "gte",
    "gt",
    "lte",
    "lt",
    "between",
    "contains",
    "has",
    "exists",
]


class FilterRule(Schema):
    """One filter rule of the image browser.

    ``key`` names the thing filtered (class, attribute, tag, annotator, reviewer,
    status, stage, confidence, agreement, comments, size, origin, updated,
    similarity, col, field, meta, text, split, flagged, objects, predictions,
    filename, track, id). ``op`` is the comparison; ``value`` its operand.
    """

    key: str = Field(min_length=1, max_length=80)
    op: FilterOp = "eq"
    value: JsonValue = None
    # attribute / field / meta / tag keys, or the column key for `col`.
    name: str | None = Field(default=None, max_length=80)
    column: str | None = Field(default=None, max_length=80)
    # Restrict annotation-based rules to one task (its key).
    task: str | None = Field(default=None, max_length=64)
    # Attribute rules: only objects of this class.
    class_name: str | None = Field(
        default=None, max_length=255, validation_alias=AliasChoices("class", "class_name")
    )
    # size: width, height, area, min_side, max_side.
    dimension: Literal["width", "height", "area", "min_side", "max_side"] | None = None
    # agreement: agreement (default) or agreement_ai.
    target: Literal["agreement", "agreement_ai"] | None = None
    # similarity: an example image filename or a text description, with a floor.
    image: str | None = None
    text: str | None = None
    min_score: float | None = Field(default=None, ge=-1.0, le=1.0)
    limit: int | None = Field(
        default=None,
        ge=1,
        le=10_000,
        description="Similarity: keep at most this many matches (default 1000).",
    )
    # updated: the time zone its dates are in.
    tz: str | None = Field(default=None, max_length=64, description="updated: " + TZ_HELP)
    # comments: any (default), comment or issue.
    kind: Literal["any", "comment", "issue"] | None = None


class FilterGroup(Schema):
    """Rules combined with AND, OR or NOT. Groups nest."""

    op: Literal["and", "or", "not"] = "and"
    rules: list[FilterRule | FilterGroup] = Field(default_factory=list, max_length=200)


FilterGroup.model_rebuild()

FilterNode = FilterRule | FilterGroup


# --------------------------------------------------------------- bulk actions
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
        default=None, description="Only what the caller's queue holds: annotate or review."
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
    # accept/discard predictions
    min_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    origin: str | None = Field(default=None, description="accepted/discarded predictions of this origin.")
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

    @model_validator(mode="after")
    def _required_arguments(self) -> BulkRequest:
        if self.action == "status" and self.stage is None:
            raise ValueError("status needs stage")
        if self.action == "split" and self.split is None:
            raise ValueError("split needs the split name (or empty to clear)")
        if self.action == "tag" and self.value is None and self.mode != "remove":
            raise ValueError("tag needs value")
        if self.action == "export" and not self.format and not self.tasks:
            raise ValueError("export needs format, or a format per task")
        return self


class TimeReport(Schema):
    """Active seconds spent on one image visit; idle gaps are removed by the editor."""

    seconds: float = Field(gt=0.0, le=86_400.0)


class TimeRecorded(Schema):
    image: str
    recorded: float = Field(description="Seconds stored for this visit.")
    total: float = Field(description="Seconds you have reported on this image so far.")


# ------------------------------------------------------------------ analytics
class PersonAnalytics(Schema):
    user_id: int | None
    username: str
    name: str
    initials: str | None = None
    images: int = Field(description="Images the person annotated or worked on in the period.")
    objects: int = Field(description="Human annotations (including submitted passes) they made.")
    time_seconds: float = Field(description="Active seconds reported in the period.")
    time_per_image: float | None = Field(description="Active seconds per annotated image; null without work.")
    reviews_accepted: int = Field(description="Images they approved as reviewer in the period.")
    reviews_rejected: int = Field(description="Rejections/issues they filed in the period.")
    review_accept_rate: float | None = Field(description="Accepted / (accepted + rejected); null with none.")
    predictions_accepted: int = Field(description="Model/agent predictions they accepted.")
    predictions_rejected: int = Field(description="Model/agent predictions they discarded.")
    accept_rate: float | None = Field(description="Accepted / (accepted + rejected); null with none.")
    agreement: float | None = Field(description="Mean image agreement where they annotated; null without.")
    accuracy: float | None = Field(
        description="How closely their submitted passes match other people's on the same images, 0 to 1 "
        "(F1 for shapes, OKS for keypoints, character accuracy for text); null until someone else "
        "submitted a pass on one."
    )


class DayAnalytics(Schema):
    day: str = Field(description="YYYY-MM-DD, in the report's time zone.")
    images: int = Field(description="Images that received human annotations that day.")
    objects: int = Field(description="Human annotations created or updated that day.")
    time_seconds: float = Field(description="Active time reported that day.")
    reviewed: int = Field(description="Images approved that day.")
    predictions_accepted: int = 0
    predictions_rejected: int = 0


class AnalyticsTotals(Schema):
    images: int
    annotated_images: int
    reviewed_images: int
    objects: int
    time_seconds: float
    time_per_image: float | None
    predictions_accepted: int
    predictions_rejected: int
    accept_rate: float | None
    agreement: float | None


class ProjectAnalytics(Schema):
    """A project's work in a period: per person and per day."""

    project: str
    from_date: str = Field(description="YYYY-MM-DD, inclusive.")
    to_date: str = Field(description="YYYY-MM-DD, inclusive.")
    tz: str = Field(default="UTC", description="The time zone the days are in.")
    totals: AnalyticsTotals
    people: list[PersonAnalytics]
    by_day: list[DayAnalytics]


__all__ = [
    "AnalyticsTotals",
    "BulkAction",
    "BulkRequest",
    "DayAnalytics",
    "FilterGroup",
    "FilterNode",
    "FilterOp",
    "FilterRule",
    "PersonAnalytics",
    "ProjectAnalytics",
    "TimeRecorded",
    "TimeReport",
]
