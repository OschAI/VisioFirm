"""The attribute values that a file carries, as a class's attributes hold them."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import replace

from pydantic import JsonValue

from visiofirm.annotypes.keypoints import validate_skeleton
from visiofirm.core.fields import (
    AttributeDef,
    ClassSchema,
    clean_value,
    dump_values,
    json_fault,
    reconcile_values,
)
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.services.imports.values import Unreadable, json_in


def from_text(defn: AttributeDef, text: str) -> JsonValue:
    """An attribute's value out of its text; a text that does not fit stays one, and is dropped later."""
    if defn.type in ("bool", "boolean"):
        return text.strip().lower() in ("true", "1", "yes", "on")
    if defn.type in ("number", "count", "rating"):
        try:
            value = float(text)
            return int(value) if defn.type != "number" or value.is_integer() else value
        except (ValueError, OverflowError):
            return text
    if defn.type == "multi":
        if text.strip().startswith("["):
            with suppress(Unreadable):
                parsed = json_in(text)
                if isinstance(parsed, list):
                    return parsed
        return [part.strip() for part in text.split(",") if part.strip()]
    return text


def of_element(element: ET.Element, schema: ClassSchema | None) -> dict[str, JsonValue]:
    """The ``<attribute name="...">value</attribute>`` children of a CVAT shape; None for one that is empty.

    What the class does not have stays a text.
    """
    by_key = {defn.key: defn for defn in (schema.attributes if schema is not None else ())}
    named = ((child.get("name", ""), child.text or "") for child in element if child.tag == "attribute")
    return {
        name: None if not text else from_text(by_key[name], text) if name in by_key else text
        for name, text in named
    }


def tell_unfit(
    values: Mapping[str, JsonValue], defs: Sequence[AttributeDef], leave_out: Callable[[str], None]
) -> None:
    """Tell ``leave_out`` of the values that the class's attributes do not take, and why."""
    by_key = {defn.key: defn for defn in defs}
    for key, value in values.items():
        if value not in (None, "", []) and (fault := _fault_of(by_key.get(key), value)):
            leave_out(f"attribute {key[:64]!r} {fault}")


def _fault_of(defn: AttributeDef | None, value: JsonValue) -> str | None:
    if defn is None:
        return "that the class does not have"
    if fault := json_fault(value):
        return fault
    try:
        clean_value(defn, value)
    except ValueError:
        return "with a value that it does not take"
    return None


def with_values(
    annotation: Annotation,
    raw: object,
    schema: ClassSchema | None,
    leave_out: Callable[[str], None],
) -> Annotation:
    """The object with the values of ``raw`` that its class accepts, and the defaults of the others.

    ``leave_out`` is told of those that cannot be stored.
    """
    defs = schema.attributes if schema is not None else ()
    values: Mapping[str, JsonValue] = raw if isinstance(raw, dict) else {}
    tell_unfit(values, defs, leave_out)
    found = replace(annotation, attributes=dump_values(reconcile_values(defs, values)))
    if found.kind is AnnotationKind.KEYPOINTS:
        validate_skeleton(found, schema.skeleton if schema is not None else None)
    return found
