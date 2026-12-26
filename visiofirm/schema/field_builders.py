"""Builders of item fields: ``Choice("time_of_day", options=["day", "night"], required=True)``.

Each returns the pydantic model the REST API reads and writes. ``default_from="meta.site"`` takes a field's
default from the item's metadata.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import JsonValue

from visiofirm.core.fields import AttributeDef, DeriveEvents, ShowIf

ShowIfInput = ShowIf | dict[str, JsonValue] | None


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
