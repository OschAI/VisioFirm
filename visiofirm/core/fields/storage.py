"""Field schemas and values as they are stored: read from JSON and written to it."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from pydantic import JsonValue

from visiofirm.core.fields.definitions import AttributeDef
from visiofirm.core.fields.schema import parse_attribute_schema
from visiofirm.errors import ValidationFailed


def load_attribute_schema(text: str | None, *, media: str | None = None) -> list[AttributeDef]:
    """Read a stored schema column; blank or ``[]`` is no attributes."""
    if not text:
        return []
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        raise ValidationFailed("Stored attribute schema is not valid JSON") from None
    return parse_attribute_schema(raw, media=media)


def dump_attribute_schema(defs: Sequence[AttributeDef]) -> str:
    return json.dumps(
        [defn.model_dump(mode="json", exclude_none=True) for defn in defs],
        separators=(",", ":"),
    )


def dump_values(values: Mapping[str, JsonValue]) -> str | None:
    """Canonical JSON for the attribute column; ``None`` when empty."""
    if not values:
        return None
    return json.dumps(dict(sorted(values.items())), separators=(",", ":"), sort_keys=True)


def load_values(text: str | None) -> dict[str, JsonValue]:
    """Read stored attribute values; a corrupt value reads as none."""
    if not text:
        return {}
    try:
        raw = json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return {}
    return dict(raw) if isinstance(raw, dict) else {}
