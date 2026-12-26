"""The values an object or an item carries, checked against its fields."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import suppress

from pydantic import JsonValue

from visiofirm.core.fields.cleaning import clean_value
from visiofirm.core.fields.definitions import AttributeDef
from visiofirm.core.fields.kinds import BOOL_TYPES, CHOICE_TYPES, DATE_TYPES
from visiofirm.errors import ValidationFailed


def normalize_values(
    schema: Sequence[AttributeDef],
    values: Mapping[str, JsonValue] | None,
    *,
    check_unknown: bool = True,
    apply_defaults: bool = True,
    meta: Mapping[str, JsonValue] | None = None,
) -> dict[str, JsonValue]:
    """Check the values an object or item carries against its field schema.

    Empty values (null, an empty choice, date, list or text) are not
    stored. Unknown keys are refused unless ``check_unknown`` is false, as
    when importing a dataset written before a field was removed.
    """
    if values is None:
        return {}
    if not isinstance(values, Mapping):
        raise ValidationFailed("Attribute values must be a JSON object")
    by_key = {defn.key: defn for defn in schema}
    out: dict[str, JsonValue] = {}
    for key, raw in values.items():
        defn = by_key.get(key)
        if defn is None:
            if check_unknown:
                raise ValidationFailed("Unknown attribute", attribute=key, known=sorted(by_key))
            continue
        if is_empty(defn, raw):
            continue
        try:
            out[key] = clean_value(defn, raw)
        except ValueError as exc:
            raise ValidationFailed(f"Attribute {key}: {exc}", attribute=key, type=defn.type) from None
    if apply_defaults:
        fill_defaults(schema, out, meta)
    return out


def reconcile_values(
    schema: Sequence[AttributeDef],
    values: Mapping[str, JsonValue] | None,
    *,
    meta: Mapping[str, JsonValue] | None = None,
) -> dict[str, JsonValue]:
    """Keep the values a field schema still accepts, dropping unknown keys and
    values that no longer fit, and fill defaults. Used when a schema changes,
    a class is relabelled, or a dataset written under another schema is read.
    An explicit ``default`` wins over ``default_from`` metadata; hidden
    (``show_if``) fields get no default."""
    by_key = {defn.key: defn for defn in schema}
    out: dict[str, JsonValue] = {}
    for key, raw in (values or {}).items():
        defn = by_key.get(key)
        if defn is None or is_empty(defn, raw):
            continue
        try:
            out[key] = clean_value(defn, raw)
        except ValueError:
            continue
    fill_defaults(schema, out, meta)
    return out


def is_empty(defn: AttributeDef, raw: JsonValue) -> bool:
    """Whether ``raw`` stands for no value, which is not stored."""
    if defn.type in CHOICE_TYPES | DATE_TYPES or defn.type == "text":
        return raw is None or raw == ""
    if defn.type == "multi":
        return raw is None or (isinstance(raw, (list, tuple)) and not raw)
    return raw is None


def fill_defaults(
    schema: Sequence[AttributeDef], out: dict[str, JsonValue], meta: Mapping[str, JsonValue] | None
) -> None:
    """Give the fields shown and left empty their default, unless it no longer fits the field."""
    # Those that others show come last: they are shown by a default too.
    for defn in sorted(schema, key=lambda defn: defn.show_if is not None):
        if defn.key in out or not is_shown(defn, out):
            continue
        default = defn.default
        if default is None and defn.default_from is not None and meta:
            default = meta.get(defn.default_from.removeprefix("meta."))
        if default is not None:
            with suppress(ValueError):
                out[defn.key] = clean_value(defn, default)


def is_shown(defn: AttributeDef, values: Mapping[str, JsonValue]) -> bool:
    """Whether a field is asked for beside these ``values``: its ``show_if`` can hide it."""
    return defn.show_if is None or defn.show_if.matches(values.get(defn.show_if.field))


def is_missing(defn: AttributeDef, value: JsonValue | None) -> bool:
    """Whether ``value`` leaves a field unfilled. A required bool must be checked."""
    if defn.type in BOOL_TYPES:
        return value is not True
    if value is None:
        return True
    if defn.type in CHOICE_TYPES | DATE_TYPES or defn.type == "text":
        return value == "" or (isinstance(value, str) and not value.strip())
    if defn.type == "multi":
        return not value
    return False


def missing_required(schema: Sequence[AttributeDef], values: Mapping[str, JsonValue] | None) -> list[str]:
    """The keys of required fields an object leaves unfilled, of those that are shown."""
    current = values or {}
    return [
        defn.key
        for defn in schema
        if defn.required and is_shown(defn, current) and is_missing(defn, current.get(defn.key))
    ]
