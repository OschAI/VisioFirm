"""The classes that annotation files list, with the attributes their objects' values fit: what a new project can take over."""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, field

from pydantic import JsonValue

from visiofirm.core.fields import AttributeDef, json_fault
from visiofirm.core.fields.kinds import AttributeType
from visiofirm.core.fields.schema import MAX_ATTRIBUTES
from visiofirm.schema.class_names import fault_of
from visiofirm.schemas.uploads import FoundClass

_MOST_CHOICES = 20  # with more, or longer ones, it is a text
_LONGEST_CHOICE = 60


def _kind_of(value: JsonValue) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return "multi"
    return ""


@dataclass(slots=True)
class _Values:
    """What one attribute's values are, over all objects of a class."""

    kinds: set[str] = field(default_factory=set)
    choices: dict[str, None] = field(default_factory=dict)
    few: bool = True

    def see(self, value: JsonValue) -> None:
        self.kinds.add(_kind_of(value))
        for text in value if isinstance(value, list) else [value]:
            if isinstance(text, str) and self.few:
                self.choices[text] = None
                self.few = len(self.choices) <= _MOST_CHOICES and 0 < len(text.strip()) <= _LONGEST_CHOICE

    def as_attribute(self, key: str) -> AttributeDef | None:
        """The definition that takes every one of them; None when there is none."""
        kinds: dict[str, AttributeType] = {"bool": "bool", "number": "number", "text": "text"}
        [kind, *others] = self.kinds
        if others or not (kind in kinds or (kind == "multi" and self.few)):
            return None
        with suppress(ValueError):  # a key that no attribute can have
            if kind == "multi":
                return AttributeDef(key=key, type="multi", options=list(self.choices))
            if kind == "text" and self.few:
                return AttributeDef(key=key, type="select", options=list(self.choices))
            return AttributeDef(key=key, type=kinds[kind])
        return None


class FoundClasses:
    """Collects them, in the order of the files: that is the classes' numbers in a YOLO export."""

    def __init__(self) -> None:
        self._classes: dict[str, dict[str, _Values]] = {}

    def add(self, names: Iterable[str]) -> None:
        for name in map(str.strip, names):
            if name and fault_of(name) is None and json_fault(name) is None:
                self._classes.setdefault(name, {})

    def see(self, name: str, values: object) -> None:
        """An object of the class, with what its file has as its attributes."""
        found = self._classes.get(name.strip())
        if found is None or not isinstance(values, dict):
            return
        for key, value in values.items():
            if value in (None, "", []) or json_fault([key, value]):
                continue
            if key in found or len(found) < MAX_ATTRIBUTES:
                found.setdefault(key, _Values()).see(value)

    def listed(self) -> list[FoundClass]:
        return [
            FoundClass(
                name=name,
                attributes=[defn for key, held in values.items() if (defn := held.as_attribute(key))],
            )
            for name, values in self._classes.items()
        ]
