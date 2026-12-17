"""The ``project.json`` document: a project's tasks, item fields and custom columns.

This is the one document the *Tasks & fields* settings page edits and the REST
API, SDK and agent tools read and write (``GET/PUT /projects/{name}/schema``).
It is versioned: every accepted change writes a snapshot to ``project_schema``
and bumps ``project.schema_version``; destructive changes need an impact
preview and an explicit strategy (``archive`` or ``map``).

Object attributes live in each class of a task (the shared field engine in
:mod:`visiofirm.fields`); item fields are the top-level ``fields`` list.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from visiofirm.domain import Media
from visiofirm.fields import AttributeDef
from visiofirm.keys import normalize_class_key
from visiofirm.skeletons import Skeleton

KEY_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"
FIELD_KEY_PATTERN = r"^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$"
MAX_COLUMNS = 10

ColumnFormat = Literal["text", "number", "percent", "ratio", "date", "datetime", "choice", "boolean", "badge"]
AggregateOp = Literal["count", "mean", "sum", "min", "max", "ratio", "text_ratio", "text_count"]
PredictionStat = Literal["max_confidence", "mean_confidence", "min_confidence", "count"]


class DocModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class FieldColumnSource(DocModel):
    """An item field's value, editable in the editor."""

    type: Literal["field"] = "field"
    field: str = Field(pattern=FIELD_KEY_PATTERN)


class MetaColumnSource(DocModel):
    """A read-only item metadata key (device, site, shift...)."""

    type: Literal["meta"] = "meta"
    meta: str = Field(pattern=FIELD_KEY_PATTERN)


class CountColumnSource(DocModel):
    """How many objects a task has (optionally of one class), or its timeline items."""

    type: Literal["count"] = "count"
    task: str = Field(pattern=KEY_PATTERN)
    cls: str | None = Field(
        default=None,
        validation_alias=AliasChoices("cls", "class"),
        description="A class name of the task; every class when omitted.",
    )


class AgreementColumnSource(DocModel):
    """How far annotators agree on a task (or on one item field); give exactly one of them."""

    type: Literal["agreement"] = "agreement"
    task: str | None = Field(default=None, pattern=KEY_PATTERN)
    field: str | None = Field(default=None, pattern=FIELD_KEY_PATTERN)

    @model_validator(mode="after")
    def _exactly_one(self) -> AgreementColumnSource:
        if (self.task is None) == (self.field is None):
            raise ValueError("Give exactly one of task or field for an agreement column")
        return self


class AggregateColumnSource(DocModel):
    """An aggregate over a task's objects or timeline events.

    ``mean``, ``sum``, ``min`` and ``max`` aggregate the numeric/bool values of
    an attribute (``field``); ``ratio`` is the share of objects whose attribute
    is truthy or non-empty; ``text_ratio`` is the share with non-empty OCR text
    and ``text_count`` how many have it.
    """

    type: Literal["aggregate"] = "aggregate"
    task: str = Field(pattern=KEY_PATTERN)
    cls: str | None = Field(
        default=None,
        validation_alias=AliasChoices("cls", "class"),
        description="Only this class; every class when omitted.",
    )
    field: str | None = Field(
        default=None, pattern=FIELD_KEY_PATTERN, description="Attribute key for mean/sum/min/max/ratio."
    )
    op: AggregateOp = "count"


class PredictionColumnSource(DocModel):
    """A statistic of a task's model predictions, of every run or of one ``run_id``."""

    type: Literal["prediction"] = "prediction"
    task: str = Field(pattern=KEY_PATTERN)
    stat: PredictionStat = "max_confidence"
    run_id: str | None = Field(default=None, max_length=32)


ColumnSource = Annotated[
    FieldColumnSource
    | MetaColumnSource
    | CountColumnSource
    | AgreementColumnSource
    | AggregateColumnSource
    | PredictionColumnSource,
    Field(discriminator="type"),
]


class ColumnDoc(DocModel):
    key: str = Field(pattern=KEY_PATTERN)
    name: str = Field(min_length=1, max_length=255)
    source: ColumnSource
    format: ColumnFormat | None = Field(
        default=None, description="How the value is shown; derived from the source/field when omitted."
    )
    position: int | None = Field(default=None, ge=0)
    sortable: bool = True
    filterable: bool = True
    show_in_grid: bool = True
    show_in_editor: bool = False


class ClassDoc(DocModel):
    name: str = Field(min_length=1, max_length=255)
    attributes: list[AttributeDef] = Field(default_factory=list)
    skeleton: Skeleton | None = None
    #: The key that picks the class in the editors, besides 1-9 by position.
    hotkey: str | None = None

    @field_validator("hotkey")
    @classmethod
    def _hotkey(cls, value: str | None) -> str | None:
        return normalize_class_key(value) if value else None

    @field_validator("skeleton", mode="before")
    @classmethod
    def _skeleton(cls, value: object) -> object:
        if isinstance(value, str):
            from visiofirm.skeletons import parse_skeleton

            return parse_skeleton(value)
        return value


class TaskDoc(DocModel):
    key: str = Field(pattern=KEY_PATTERN)
    name: str | None = Field(default=None, max_length=255)
    type: str = Field(max_length=64)
    config: dict[str, JsonValue] = Field(default_factory=dict)
    classes: list[ClassDoc] = Field(default_factory=list)
    archived: bool = False
    position: int | None = Field(default=None, ge=0)
    agreement_weight: float = Field(default=1.0, ge=0.0)

    @field_validator("classes", mode="before")
    @classmethod
    def _class_names(cls, value: object) -> object:
        if isinstance(value, list):
            return [{"name": item} if isinstance(item, str) else item for item in value]
        return value


class ProjectSchemaDocument(DocModel):
    """A project's schema document: ``tasks``, ``fields`` (item fields) and ``columns``."""

    version: int = Field(default=1, ge=1)
    media: Media | None = Field(default=None, description="Read-only: the project's media.")
    setup_type: str | None = Field(default=None, description="Read-only: the preset the project started as.")
    tasks: list[TaskDoc] = Field(default_factory=list)
    fields: list[AttributeDef] = Field(default_factory=list)
    columns: list[ColumnDoc] = Field(default_factory=list, max_length=MAX_COLUMNS)
    field_weights: dict[str, float] = Field(
        default_factory=dict, description="Agreement weight per item field key; 1.0 when omitted."
    )

    @field_validator("field_weights")
    @classmethod
    def _weights(cls, value: dict[str, float]) -> dict[str, float]:
        if any(weight < 0 for weight in value.values()):
            raise ValueError("weights must be 0 or more")
        return value

    @field_validator("columns")
    @classmethod
    def _column_keys(cls, value: list[ColumnDoc]) -> list[ColumnDoc]:
        keys = [column.key for column in value]
        if len(set(keys)) != len(keys):
            raise ValueError("column keys must be unique")
        return value

    def resolve_format(self, column: ColumnDoc) -> str:
        """The format a column uses when its definition leaves it out."""
        if column.format is not None:
            return column.format
        fields = {defn.key: defn for defn in self.fields}
        if column.source.type == "field":
            defn = fields.get(column.source.field)
            if defn is not None:
                return {
                    "select": "choice",
                    "choice": "choice",
                    "multi": "choice",
                    "bool": "boolean",
                    "boolean": "boolean",
                    "number": "number",
                    "count": "number",
                    "rating": "number",
                    "text": "text",
                    "date": "date",
                    "datetime": "datetime",
                }.get(defn.type, "text")
        if column.source.type == "meta":
            return "text"
        if column.source.type == "count":
            return "number"
        if column.source.type == "agreement":
            return "percent"
        if column.source.type == "aggregate":
            return "ratio" if column.source.op in ("ratio", "text_ratio") else "number"
        if column.source.type == "prediction":
            return "percent" if column.source.stat != "count" else "number"
        return "text"
