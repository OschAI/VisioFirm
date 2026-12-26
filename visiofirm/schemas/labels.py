"""Wire contracts for fields, item metadata, timeline items, custom columns,
schema versions and templates. Re-exported by :mod:`visiofirm.schemas`."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AliasChoices, Field, JsonValue, model_validator

from visiofirm.domain import Media
from visiofirm.schema.document import (
    ColumnFormat,
    ColumnSource,
    ProjectSchemaDocument,
)
from visiofirm.schemas.base import Kept, Schema
from visiofirm.schemas.names import ClassLabel


class ProjectColumnOut(Schema):
    id: int
    key: str
    name: str
    source: ColumnSource
    format: ColumnFormat
    position: int
    sortable: bool
    filterable: bool
    show_in_grid: bool
    show_in_editor: bool


class ColumnCreate(Schema):
    key: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=255)
    source: ColumnSource
    format: ColumnFormat | None = None
    position: int | None = Field(default=None, ge=0)
    sortable: bool = True
    filterable: bool = True
    show_in_grid: bool = True
    show_in_editor: bool = False


class ColumnUpdate(Schema):
    name: Kept[Annotated[str, Field(min_length=1, max_length=255)]] = None
    source: Kept[ColumnSource] = None
    format: Kept[ColumnFormat] = None
    position: Kept[Annotated[int, Field(ge=0)]] = None
    sortable: Kept[bool] = None
    filterable: Kept[bool] = None
    show_in_grid: Kept[bool] = None
    show_in_editor: Kept[bool] = None


class SchemaImpact(Schema):
    """One destructive part of a schema change, and how much data it touches."""

    kind: Literal[
        "field_removed",
        "field_retyped",
        "option_removed",
        "task_removed",
        "task_retyped",
        "class_removed",
        "attribute_removed",
        "attribute_retyped",
        "attribute_option_removed",
    ]
    name: str
    task: str | None = None
    field: str | None = None
    option: str | None = None
    affected: int = Field(
        description="Responses/labels/annotations that carry the removed or retyped schema."
    )
    message: str


class SchemaUpdate(Schema):
    document: ProjectSchemaDocument
    dry_run: bool = Field(default=False, description="Return the impact preview without changing anything.")
    confirm: bool = Field(
        default=False, description="Apply a destructive change; without it the API answers 409."
    )
    strategy: Literal["archive", "map"] = Field(
        default="archive",
        description="archive: keep old values/tasks; map: drop or reconcile data that no longer fits.",
    )
    note: str | None = Field(default=None, max_length=500, description="Version note.")


class SchemaApplyResult(Schema):
    applied: bool
    dry_run: bool
    requires_confirmation: bool
    schema_version: int
    document: ProjectSchemaDocument
    impact: list[SchemaImpact] = Field(default_factory=list)
    recompute_job_id: str | None = Field(default=None)


class SchemaVersionOut(Schema):
    version: int
    created_at: str | None = None
    created_by: int | None = None
    note: str | None = None
    current: bool = False
    tasks: int = 0
    fields: int = 0
    columns: int = 0


class ValidationIssue(Schema):
    """One blocking or warning result of validating an item response."""

    severity: Literal["blocking", "warning"]
    code: str
    message: str
    field: str | None = None
    task: str | None = None
    label: str | None = None


class TimelineItemIn(Schema):
    """One timeline event or segment sent in a video item's response."""

    task: str | None = Field(
        default=None,
        description="Key of the event/segment task; the project's first matching one when omitted.",
    )
    label: ClassLabel = Field(min_length=1, description="A class of the task.")
    frame: int = Field(ge=0, validation_alias=AliasChoices("frame", "start"))
    end_frame: int | None = Field(default=None, gt=0, validation_alias=AliasChoices("end_frame", "end"))
    values: dict[str, JsonValue] = Field(default_factory=dict)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    origin: str | None = Field(default=None, max_length=120)
    run_id: str | None = Field(
        default=None,
        max_length=64,
        description="The model run that found it; one that is stored already keeps its own without it.",
    )


class TimelineItemOut(Schema):
    id: int
    task: str
    kind: Literal["event", "segment"]
    label: str
    frame: int
    end_frame: int | None = None
    seconds: float = Field(description="Start time in seconds (frame / fps).")
    end_seconds: float | None = None
    values: dict[str, JsonValue] = Field(default_factory=dict)
    schema_version: int
    origin: str | None = None
    confidence: float | None = None
    run_id: str | None = None


class ItemResponseOut(Schema):
    """One item's answers: field values, timeline events and segments."""

    item_id: int
    kind: Literal["image", "video"]
    set_id: int = Field(description="0 for the final answer; an annotation set id for a personal pass.")
    values: dict[str, JsonValue] = Field(default_factory=dict)
    fields: dict[str, JsonValue] = Field(
        default_factory=dict, description="Synonym of values: the item's field values."
    )
    events: list[TimelineItemOut] = Field(default_factory=list)
    segments: list[TimelineItemOut] = Field(default_factory=list)
    schema_version: int
    current_schema_version: int
    etag: str | None = None
    origin: str | None = None
    confidence: float | None = None
    run_id: str | None = None
    updated_at: str | None = None
    meta: dict[str, JsonValue] = Field(default_factory=dict, description="Read-only item metadata.")
    validation: list[ValidationIssue] = Field(default_factory=list)


class ItemResponseSave(Schema):
    values: dict[str, JsonValue] = Field(default_factory=dict)
    events: list[TimelineItemIn] = Field(default_factory=list)
    segments: list[TimelineItemIn] = Field(default_factory=list)
    schema_version: int | None = Field(
        default=None, ge=1, description="The schema version the client wrote against; recorded when given."
    )
    origin: str | None = Field(default=None, max_length=120)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    run_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="before")
    @classmethod
    def _shapes(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        reserved = {
            "values",
            "fields",
            "events",
            "segments",
            "schema_version",
            "origin",
            "confidence",
            "run_id",
        }
        if "values" not in data and "fields" in data:
            fields_value = data["fields"]
            data = {key: value for key, value in data.items() if key != "fields"}
            data["values"] = fields_value
        elif not any(key in data for key in reserved):
            data = {"values": data}
        return data


class ResponseValidation(Schema):
    valid: bool
    schema_version: int
    issues: list[ValidationIssue] = Field(default_factory=list)


class ItemMetaPatch(Schema):
    meta: dict[str, JsonValue] = Field(description="Keys to set; a null value removes the key.")
    replace: bool = Field(default=False, description="Replace the whole metadata object instead of merging.")

    @model_validator(mode="before")
    @classmethod
    def _wrap(cls, data: object) -> object:
        if isinstance(data, dict) and "meta" not in data:
            replace = bool(data.get("replace", False)) if isinstance(data.get("replace"), bool) else False
            return {
                "meta": {k: v for k, v in data.items() if k != "replace"},
                "replace": replace,
            }
        return data


class ItemMetaIn(Schema):
    filename: str
    meta: dict[str, JsonValue]


class ItemsMetaIn(Schema):
    items: list[ItemMetaIn] = Field(min_length=1, max_length=100_000)
    merge: bool = True

    @model_validator(mode="before")
    @classmethod
    def _shapes(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        raw = data.get("items")
        if raw is None:
            raw = data.get("metadata")
        if raw is None and not any(key in data for key in ("items", "metadata", "merge")):
            raw = data
        if raw is None:
            return data
        if isinstance(raw, dict):
            entries = [
                {"filename": name, "meta": meta} for name, meta in raw.items() if isinstance(meta, dict)
            ]
        else:
            entries = raw
        return {"items": entries, "merge": data.get("merge", True)}


class ItemMetaOut(Schema):
    item_id: int
    kind: Literal["image", "video"]
    filename: str
    meta: dict[str, JsonValue] = Field(default_factory=dict)


class MetaApplied(Schema):
    updated: int
    missing: list[str] = Field(default_factory=list, description="Names not found in the project.")


class TemplateOut(Schema):
    key: str
    name: str
    description: str = ""
    media: Media
    builtin: bool = False
    document: ProjectSchemaDocument
    created_at: str | None = None


class TemplateCreate(Schema):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    key: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    project: str | None = Field(default=None, description="Copy this project's schema into the template.")
    document: ProjectSchemaDocument | None = None

    @model_validator(mode="after")
    def _source(self) -> TemplateCreate:
        if (self.project is None) == (self.document is None):
            raise ValueError("Give one of project or document")
        return self
