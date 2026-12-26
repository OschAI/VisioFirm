"""What a field is: its type, its options and when it is shown."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from visiofirm.core.fields.cleaning import clean_value
from visiofirm.core.fields.kinds import (
    CHOICE_TYPES,
    NUMBER_TYPES,
    TYPE_ALIASES,
    AttributeScope,
    AttributeType,
)
from visiofirm.core.skeletons import Skeleton

DEFAULT_FROM_PATTERN = r"^meta\.[a-zA-Z_][a-zA-Z0-9_-]{0,63}$"


class ShowIf(BaseModel):
    """Show a field only when another field has one of the values given (one level)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)

    field: str = Field(pattern=r"^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$")
    equals: JsonValue = Field(default=None, description="Show when the field equals this value.")
    in_: list[JsonValue] | None = Field(
        default=None, alias="in", description="Show when the field is one of these values."
    )

    @model_validator(mode="after")
    def _one_condition(self) -> Self:
        if self.equals is None and self.in_ is None:
            raise ValueError("show_if needs equals or in")
        if self.equals is not None and self.in_ is not None:
            raise ValueError("show_if takes equals or in, not both")
        return self

    def matches(self, value: JsonValue | None) -> bool:
        if self.in_ is not None:
            return value in self.in_
        return value == self.equals


class DeriveEvents(BaseModel):
    """A count field derived from one of the video's event tasks."""

    model_config = ConfigDict(extra="forbid")

    task: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$", description="Key of the event task.")
    mode: Literal["must_match", "suggest"] = Field(
        default="suggest",
        description="must_match: a mismatching count blocks; suggest: it only warns.",
    )


class AttributeDef(BaseModel):
    """One field a class (or an item) asks for. Object attributes and item fields
    share this definition, its value checks and its filters."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(
        pattern=r"^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$",
        max_length=64,
        description="Stable name, used as the value's key and in filters.",
    )
    type: AttributeType
    options: list[str] = Field(default_factory=list, description="The choices of a select or multi field.")
    default: JsonValue = Field(default=None, description="Value a new object or item starts with.")
    required: bool = Field(
        default=False, description="Approving an object or item with no value for it is refused."
    )
    scope: AttributeScope = Field(
        default="frame", description="track: one value for a video track; frame: one per frame."
    )
    hotkey: str | None = Field(
        default=None,
        pattern=r"^(?:(?:alt|shift|ctrl)\+)?[1-9]$",
        description="Alt+<hotkey> toggles an object attribute; Shift+<hotkey> for an item field.",
    )
    description: str | None = Field(default=None, max_length=500)
    # Item field options. The shared engine accepts them everywhere; a class
    # attribute simply uses the subset its editor shows.
    min: float | None = Field(default=None, description="Smallest value of a number, count or rating.")
    max: float | None = Field(default=None, description="Largest value of a number, count or rating.")
    pattern: str | None = Field(
        default=None, max_length=500, description="Regular expression a text value must match whole."
    )
    tolerance: float | None = Field(
        default=None, ge=0.0, description="Agreement tolerance: numbers/dates in days for dates, ratings +-k."
    )
    show_if: ShowIf | None = Field(
        default=None, description="Show only when another field on the same item/object has a value."
    )
    group: str | None = Field(default=None, max_length=64, description="Side-panel group of this field.")
    default_from: str | None = Field(
        default=None,
        pattern=DEFAULT_FROM_PATTERN,
        description="Item fields: take the default from an item metadata key (meta.<key>).",
    )
    derive: DeriveEvents | None = Field(
        default=None, description="Count fields on video items: derive from an event task's events."
    )

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        values = dict(data)
        _read_range(values)
        _read_show_if(values)
        _read_derive(values)
        return values

    @field_validator("type", mode="before")
    @classmethod
    def _type(cls, value: object) -> object:
        if isinstance(value, str):
            text = value.strip().lower()
            return TYPE_ALIASES.get(text, text)
        return value

    @field_validator("hotkey", mode="before")
    @classmethod
    def _hotkey(cls, value: object) -> object:
        if isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if isinstance(value, str):
            text = value.strip().lower().replace(" ", "")
            if not text:
                return None
            if text.startswith("alt+"):
                # 1.6/W5 attributes wrote "Alt+1" for Alt+1; Alt stays the default modifier.
                text = text[4:]
            return text
        return value

    @model_validator(mode="after")
    def _check(self) -> Self:
        self._check_options()
        self._check_range()
        self._check_pattern()
        if self.derive is not None and self.type != "count":
            raise ValueError("derive is for count fields")
        if self.show_if is not None and self.show_if.field == self.key:
            raise ValueError("show_if cannot refer to the field itself")
        if self.default is not None:
            try:
                clean_value(self, self.default)
            except ValueError as exc:
                raise ValueError(f"Default: {exc}") from None
        return self

    def _check_options(self) -> None:
        if self.type in CHOICE_TYPES or self.type == "multi":
            if not self.options:
                raise ValueError(f"A {self.type} field needs options")
            if len(set(self.options)) != len(self.options):
                raise ValueError("Options must be unique")
            if any(not option.strip() for option in self.options):
                raise ValueError("Options must not be blank")
        elif self.options:
            raise ValueError(f"Only select and multi fields have options, not {self.type}")

    def _check_range(self) -> None:
        if self.min is None and self.max is None:
            return
        if self.type not in NUMBER_TYPES:
            raise ValueError(f"min/max are for number, count and rating fields, not {self.type}")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min must not be greater than max")

    def _check_pattern(self) -> None:
        if self.pattern is None:
            return
        if self.type != "text":
            raise ValueError("pattern is for text fields")
        try:
            re.compile(self.pattern)
        except re.error as exc:
            raise ValueError(f"pattern is not a valid regular expression: {exc}") from None


def _read_range(values: dict[str, object]) -> None:
    """``range: [low, high]`` as ``min`` and ``max``."""
    if values.get("range") is None:
        return
    span = values.pop("range")
    if isinstance(span, (list, tuple)) and len(span) == 2:
        values.setdefault("min", span[0])
        values.setdefault("max", span[1])


def _read_show_if(values: dict[str, object]) -> None:
    """``value`` in a ``show_if`` as ``equals``."""
    show_if = values.get("show_if")
    if isinstance(show_if, dict) and "value" in show_if and "equals" not in show_if:
        others = {key: value for key, value in show_if.items() if key != "value"}
        values["show_if"] = {**others, "equals": show_if["value"]}


def _read_derive(values: dict[str, object]) -> None:
    """The flat spellings of ``derive``: an event task's key, with its mode beside it."""
    if values.get("derive") is not None:
        return
    task = values.pop("from_events", None) or values.pop("event_task", None) or values.pop("events", None)
    mode = values.pop("mode", None)
    must = values.pop("must_match", None)
    if task is not None:
        values["derive"] = {"task": task, "mode": "must_match" if must else (mode or "suggest")}


@dataclass(frozen=True, slots=True)
class ClassSchema:
    """A class's attribute schema, its skeleton template (keypoint tasks) and the key that picks it."""

    name: str
    attributes: tuple[AttributeDef, ...] = ()
    skeleton: Skeleton | None = None
    hotkey: str | None = None
