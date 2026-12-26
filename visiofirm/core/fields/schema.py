"""A list of fields, checked: each definition, and how they go together."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from visiofirm.core.fields.definitions import AttributeDef
from visiofirm.errors import ValidationFailed, validation_detail

MAX_ATTRIBUTES = 100


def parse_field_schema(raw: object, *, media: str | None = None) -> list[AttributeDef]:
    """Validate a list of fields (class attributes or item fields); ``media`` restricts track scope."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValidationFailed("A field schema is a list")
    if len(raw) > MAX_ATTRIBUTES:
        raise ValidationFailed(f"A schema has at most {MAX_ATTRIBUTES} fields", given=len(raw))
    defs: list[AttributeDef] = []
    for item in raw:
        try:
            defs.append(item if isinstance(item, AttributeDef) else AttributeDef.model_validate(item))
        except ValueError as exc:
            raise ValidationFailed("Invalid field definition", errors=validation_detail(exc)) from None
    _check_unique(defs)
    _check_conditions(defs)
    if media is not None and media != "video":
        track = [defn.key for defn in defs if defn.scope == "track"]
        if track:
            raise ValidationFailed("Track-scoped attributes are only for video projects", attributes=track)
    return defs


def _check_unique(defs: Sequence[AttributeDef]) -> None:
    duplicates = _repeated([defn.key for defn in defs])
    if duplicates:
        raise ValidationFailed("Field keys must be unique", keys=duplicates)
    hotkeys = _repeated([defn.hotkey for defn in defs if defn.hotkey])
    if hotkeys:
        raise ValidationFailed("Two fields share a hotkey", hotkeys=hotkeys)


def _repeated(names: Sequence[str]) -> list[str]:
    return sorted(name for name, times in Counter(names).items() if times > 1)


def _check_conditions(defs: Sequence[AttributeDef]) -> None:
    """Each ``show_if`` names a field of the schema that is not conditional itself."""
    by_key = {defn.key: defn for defn in defs}
    for defn in defs:
        if defn.show_if is None:
            continue
        target = by_key.get(defn.show_if.field)
        if target is None:
            raise ValidationFailed(
                "show_if names a field that does not exist", field=defn.key, show_if=defn.show_if.field
            )
        if target.show_if is not None:
            raise ValidationFailed(
                "show_if is one level: it cannot depend on another conditional field",
                field=defn.key,
                show_if=defn.show_if.field,
            )


def parse_attribute_schema(raw: object, *, media: str | None = None) -> list[AttributeDef]:
    """Validate a class's attribute list; ``media`` restricts track scope to video."""
    return parse_field_schema(raw, media=media)
