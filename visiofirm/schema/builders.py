"""SDK builders for field, column and timeline-item definitions.

    from visiofirm.schema import Choice, Count, Column

    project.fields.add(Choice("time_of_day", options=["day", "dusk", "night"], required=True))
    project.fields.add(Count("cases_placed", events="case_placed", mode="must_match"))
    project.columns.add(Column.count("Pedestrians", task="pose", cls="person"), show_in_editor=True)

``default_from="meta.site"`` takes a field's default from the item's metadata.

Every builder returns the same pydantic model the REST API reads and writes
(:class:`~visiofirm.sdk.schemas.AttributeDef` for fields,
:class:`~visiofirm.schema.document.ColumnDoc` for columns, ``Event``/``Segment``
for one timeline item of a video response).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from visiofirm.fields import AttributeDef, DeriveEvents, ShowIf
from visiofirm.schema.document import (
    AggregateColumnSource,
    AgreementColumnSource,
    ColumnDoc,
    ColumnFormat,
    CountColumnSource,
    FieldColumnSource,
    MetaColumnSource,
    PredictionColumnSource,
    PredictionStat,
)

ShowIfInput = ShowIf | dict[str, JsonValue] | None


def _base(key: str, required: bool, default: JsonValue, **extra: object) -> dict[str, object]:
    values: dict[str, object] = {"key": key, "required": required}
    if default is not None:
        values["default"] = default
    for name, value in extra.items():
        if value is not None:
            values[name] = value
    return values


def _field(key: str, type_name: str, **values: object) -> AttributeDef:
    return AttributeDef.model_validate(
        {"key": key, "type": type_name, **{k: v for k, v in values.items() if v is not None}}
    )


def Number(
    key: str,
    *,
    default: float | int | None = None,
    required: bool = False,
    min: float | None = None,
    max: float | None = None,
    range: Sequence[float] | None = None,
    tolerance: float | None = None,
    group: str | None = None,
    hotkey: str | None = None,
    show_if: ShowIfInput = None,
    default_from: str | None = None,
    description: str | None = None,
) -> AttributeDef:
    if range is not None and len(range) == 2:
        min = min if min is not None else range[0]
        max = max if max is not None else range[1]
    return _field(
        key,
        "number",
        required=required,
        default=default,
        min=min,
        max=max,
        tolerance=tolerance,
        group=group,
        hotkey=hotkey,
        show_if=show_if,
        default_from=default_from,
        description=description,
    )


def Count(
    key: str,
    *,
    default: int | None = None,
    required: bool = False,
    min: float | None = None,
    max: float | None = None,
    tolerance: float | None = None,
    events: str | None = None,
    mode: Literal["must_match", "suggest"] = "suggest",
    derive: dict[str, JsonValue] | DeriveEvents | None = None,
    group: str | None = None,
    hotkey: str | None = None,
    show_if: ShowIfInput = None,
    default_from: str | None = None,
    description: str | None = None,
) -> AttributeDef:
    """A whole count. ``events`` (with ``mode``) derives it from an event task."""
    derived: object = (
        derive if derive is not None else (DeriveEvents(task=events, mode=mode) if events else None)
    )
    return _field(
        key,
        "count",
        required=required,
        default=default,
        min=min,
        max=max,
        tolerance=tolerance,
        derive=derived,
        group=group,
        hotkey=hotkey,
        show_if=show_if,
        default_from=default_from,
        description=description,
    )


def Choice(
    key: str,
    options: Sequence[str] | None = None,
    *,
    default: str | None = None,
    required: bool = False,
    group: str | None = None,
    hotkey: str | None = None,
    show_if: ShowIfInput = None,
    default_from: str | None = None,
    description: str | None = None,
) -> AttributeDef:
    return _field(
        key,
        "choice",
        options=list(options or []),
        required=required,
        default=default,
        group=group,
        hotkey=hotkey,
        show_if=show_if,
        default_from=default_from,
        description=description,
    )


def Multi(
    key: str,
    options: Sequence[str] | None = None,
    *,
    default: list[str] | None = None,
    required: bool = False,
    group: str | None = None,
    hotkey: str | None = None,
    show_if: ShowIfInput = None,
    default_from: str | None = None,
    description: str | None = None,
) -> AttributeDef:
    return _field(
        key,
        "multi",
        options=list(options or []),
        required=required,
        default=default,
        group=group,
        hotkey=hotkey,
        show_if=show_if,
        default_from=default_from,
        description=description,
    )


def Text(
    key: str,
    *,
    default: str | None = None,
    required: bool = False,
    pattern: str | None = None,
    tolerance: float | None = None,
    group: str | None = None,
    hotkey: str | None = None,
    show_if: ShowIfInput = None,
    default_from: str | None = None,
    description: str | None = None,
) -> AttributeDef:
    return _field(
        key,
        "text",
        required=required,
        default=default,
        pattern=pattern,
        tolerance=tolerance,
        group=group,
        hotkey=hotkey,
        show_if=show_if,
        default_from=default_from,
        description=description,
    )


def Bool(
    key: str,
    *,
    default: bool | None = None,
    required: bool = False,
    group: str | None = None,
    hotkey: str | None = None,
    show_if: ShowIfInput = None,
    default_from: str | None = None,
    description: str | None = None,
) -> AttributeDef:
    return _field(
        key,
        "boolean",
        required=required,
        default=default,
        group=group,
        hotkey=hotkey,
        show_if=show_if,
        default_from=default_from,
        description=description,
    )


def Rating(
    key: str,
    *,
    min: float | None = None,
    max: float | None = None,
    default: int | None = None,
    required: bool = False,
    tolerance: float | None = None,
    group: str | None = None,
    hotkey: str | None = None,
    show_if: ShowIfInput = None,
    default_from: str | None = None,
    description: str | None = None,
) -> AttributeDef:
    return _field(
        key,
        "rating",
        min=min,
        max=max,
        tolerance=tolerance,
        required=required,
        default=default,
        group=group,
        hotkey=hotkey,
        show_if=show_if,
        default_from=default_from,
        description=description,
    )


def Date(
    key: str,
    *,
    default: str | None = None,
    required: bool = False,
    tolerance: float | None = None,
    group: str | None = None,
    hotkey: str | None = None,
    show_if: ShowIfInput = None,
    default_from: str | None = None,
    description: str | None = None,
) -> AttributeDef:
    return _field(
        key,
        "date",
        required=required,
        default=default,
        tolerance=tolerance,
        group=group,
        hotkey=hotkey,
        show_if=show_if,
        default_from=default_from,
        description=description,
    )


def DateTime(
    key: str,
    *,
    default: str | None = None,
    required: bool = False,
    tolerance: float | None = None,
    group: str | None = None,
    hotkey: str | None = None,
    show_if: ShowIfInput = None,
    default_from: str | None = None,
    description: str | None = None,
) -> AttributeDef:
    return _field(
        key,
        "datetime",
        required=required,
        default=default,
        tolerance=tolerance,
        group=group,
        hotkey=hotkey,
        show_if=show_if,
        default_from=default_from,
        description=description,
    )


# ---------------------------------------------------------------- timeline items
class Event(BaseModel):
    """One video timeline event: a moment at ``frame`` with a label and its fields."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=255)
    frame: int = Field(ge=0, description="Frame number, from 0.")
    values: dict[str, JsonValue] = Field(
        default_factory=dict, description="Values for the label class's attributes."
    )
    task: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    origin: str | None = Field(default=None, max_length=120)

    def __init__(
        self,
        label: str,
        frame: int | None = None,
        *,
        values: Mapping[str, JsonValue] | None = None,
        task: str | None = None,
        confidence: float | None = None,
        origin: str | None = None,
        **extra: object,
    ) -> None:
        if frame is None:
            frame = extra.pop("frame", None)  # type: ignore[assignment]
        if not isinstance(frame, int):
            raise ValueError("Event needs a frame number")
        if extra:
            raise TypeError(f"Unexpected arguments: {', '.join(sorted(extra))}")
        super().__init__(
            label=label,
            frame=frame,
            values=dict(values or {}),
            task=task,
            confidence=confidence,
            origin=origin,
        )


class Segment(BaseModel):
    """One video timeline segment: ``frame`` to ``end_frame`` with a label and its fields."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=255)
    frame: int = Field(ge=0, description="First frame, from 0.")
    end_frame: int = Field(gt=0, description="Last frame of the span (exclusive), greater than frame.")
    values: dict[str, JsonValue] = Field(default_factory=dict)
    task: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    origin: str | None = Field(default=None, max_length=120)

    def __init__(
        self,
        label: str,
        start: int | None = None,
        end: int | None = None,
        *,
        frame: int | None = None,
        end_frame: int | None = None,
        start_frame: int | None = None,
        stop: int | None = None,
        values: Mapping[str, JsonValue] | None = None,
        task: str | None = None,
        confidence: float | None = None,
        origin: str | None = None,
        **extra: object,
    ) -> None:
        if extra:
            raise TypeError(f"Unexpected arguments: {', '.join(sorted(extra))}")
        first = next((v for v in (frame, start, start_frame) if v is not None), None)
        last = next((v for v in (end_frame, end, stop) if v is not None), None)
        if first is None or last is None:
            raise ValueError("Segment needs a start/frame and an end/end_frame")
        if last <= first:
            raise ValueError("A segment's end must be after its start")
        super().__init__(
            label=label,
            frame=first,
            end_frame=last,
            values=dict(values or {}),
            task=task,
            confidence=confidence,
            origin=origin,
        )


def _column_key(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not slug:
        slug = "column"
    if slug[0].isdigit():
        slug = f"col_{slug}"
    return slug[:64]


def _column_doc(
    name: str,
    source: object,
    *,
    key: str | None = None,
    format: ColumnFormat | None = None,
    position: int | None = None,
    sortable: bool = True,
    filterable: bool = True,
    show_in_grid: bool = True,
    show_in_editor: bool = False,
) -> ColumnDoc:
    return ColumnDoc.model_validate(
        {
            "key": key or _column_key(name),
            "name": name,
            "source": source,
            "format": format,
            "position": position,
            "sortable": sortable,
            "filterable": filterable,
            "show_in_grid": show_in_grid,
            "show_in_editor": show_in_editor,
        }
    )


class Column:
    """Builders for custom grid columns: ``Column.field(name, field)``, ``Column.count(...)``..."""

    @staticmethod
    def field(
        name: str,
        field: str,
        *,
        key: str | None = None,
        format: ColumnFormat | None = None,
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            FieldColumnSource(field=field),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def meta(
        name: str,
        meta: str,
        *,
        key: str | None = None,
        format: ColumnFormat | None = "text",
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            MetaColumnSource(meta=meta),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def count(
        name: str,
        *,
        task: str,
        cls: str | None = None,
        key: str | None = None,
        format: ColumnFormat | None = "number",
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            CountColumnSource(task=task, cls=cls),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def agreement(
        name: str,
        *,
        task: str | None = None,
        field: str | None = None,
        key: str | None = None,
        format: ColumnFormat | None = "percent",
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        if (task is None) == (field is None):
            raise ValueError("Column.agreement takes exactly one of task= or field=")
        return _column_doc(
            name,
            AgreementColumnSource(task=task, field=field),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def aggregate(
        name: str,
        *,
        task: str,
        op: str = "count",
        cls: str | None = None,
        field: str | None = None,
        key: str | None = None,
        format: ColumnFormat | None = None,
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            AggregateColumnSource.model_validate({"task": task, "op": op, "cls": cls, "field": field}),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )

    @staticmethod
    def prediction(
        name: str,
        *,
        task: str,
        stat: PredictionStat = "max_confidence",
        run_id: str | None = None,
        key: str | None = None,
        format: ColumnFormat | None = None,
        position: int | None = None,
        sortable: bool = True,
        filterable: bool = True,
        show_in_grid: bool = True,
        show_in_editor: bool = False,
    ) -> ColumnDoc:
        return _column_doc(
            name,
            PredictionColumnSource(task=task, stat=stat, run_id=run_id),
            key=key,
            format=format,
            position=position,
            sortable=sortable,
            filterable=filterable,
            show_in_grid=show_in_grid,
            show_in_editor=show_in_editor,
        )


__all__ = [
    "Bool",
    "Choice",
    "Column",
    "Count",
    "Date",
    "DateTime",
    "Event",
    "Multi",
    "Number",
    "Rating",
    "Segment",
    "Text",
]
