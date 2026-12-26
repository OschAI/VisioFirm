"""Wire contracts for the image browser's filter trees."""

from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, Field, JsonValue

from visiofirm.core.days import TZ_HELP
from visiofirm.schemas.base import Schema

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
    min_score: float | None = Field(
        default=None,
        ge=-1.0,
        le=1.0,
        description="Similarity: the least score (default 0). For an example image; a text scores 0.2 to 0.3 "
        "with the images it describes and little less with the others, so give it a limit instead.",
    )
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
