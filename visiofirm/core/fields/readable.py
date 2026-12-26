"""Text and numbers that every database can read back."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping

from pydantic import JsonValue

# NUL, and the halves of surrogate pairs.
_UNREADABLE = re.compile("[\0\ud800-\udfff]")


def readable_text(text: str) -> str:
    """``text`` without the characters that :func:`json_fault` refuses; "?" when it has no others."""
    clean = _UNREADABLE.sub("", text)
    return clean if clean.strip() or clean == text else "?"


def json_fault(value: JsonValue) -> str | None:
    """What PostgreSQL could not read back in ``value``, which would fail every filter that meets it."""
    if isinstance(value, str):
        if "\0" in value:
            return "must not contain NUL characters"
        if _UNREADABLE.search(value):
            return "must not contain broken characters (half of a surrogate pair)"
    elif isinstance(value, float) and not math.isfinite(value):
        return "must not contain infinite numbers or NaN"
    elif isinstance(value, dict):
        return json_fault([*value, *value.values()])
    elif isinstance(value, (list, tuple)):
        return next((fault for item in value if (fault := json_fault(item))), None)
    return None


def is_nested_over(value: JsonValue, levels: int) -> bool:
    """Whether lists and objects are in each other more than ``levels`` deep."""
    if not isinstance(value, (dict, list)):
        return False
    inner = value.values() if isinstance(value, dict) else value
    return levels == 0 or any(is_nested_over(item, levels - 1) for item in inner)


def readable_json(value: object, levels: int = 64) -> object:
    """``value`` with nothing in it that a database or a JSON answer cannot hold: what is read once can be read again.

    Broken characters go, an infinite number is null, and what is nested deeper than ``levels`` is left out.
    """
    if isinstance(value, str):
        return _UNREADABLE.sub("", value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if not isinstance(value, (Mapping, list, tuple)):
        return value
    if levels == 0:
        return "..."
    if isinstance(value, Mapping):
        return {_UNREADABLE.sub("", str(key)): readable_json(item, levels - 1) for key, item in value.items()}
    return [readable_json(item, levels - 1) for item in value]


def readable_values(values: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """``values`` stored before :func:`json_fault` refused some, as migration 0025 cleans them."""

    def clean(value: JsonValue) -> JsonValue:
        if isinstance(value, list):
            return [clean(item) for item in value]
        return readable_text(value) if isinstance(value, str) else value

    return {key: clean(value) for key, value in values.items()}
