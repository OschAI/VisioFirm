"""The shared field engine: typed fields, their validation and filter compilation.

Object attributes and item fields are the same thing: a named,
typed value with a small schema. One definition lives here so both share the
types, the value checks and the SQL that filters on the stored JSON.

Fields are::

    {key, type, options, default, required, scope: track|frame, hotkey, ...}

Object attributes and item fields share the engine: ``select`` (alias
``choice``), ``multi``, ``bool`` (alias ``boolean``), ``number``, ``count``,
``rating``, ``text``, ``date`` and ``datetime``. Item fields add ``min``,
``max``, ``pattern``, ``tolerance``, ``show_if``, ``group``, ``default_from``
and ``derive`` (a count derived from a video task's events).

An attribute schema is a class's list of fields; its values are a JSON object
on the annotation, keyed by field key. Item fields have one JSON object per
item (and annotation set). Filters such as ``attr.occluded=true`` compile to
JSON expressions that work on SQLite and PostgreSQL alike.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator
from sqlalchemy import Float, and_, case, cast, exists, func, or_, select
from sqlalchemy.sql import ColumnElement

from visiofirm.errors import ValidationFailed, validation_detail
from visiofirm.skeletons import Skeleton

ATTRIBUTE_TYPES = (
    "select",
    "choice",
    "multi",
    "bool",
    "boolean",
    "number",
    "text",
    "count",
    "rating",
    "date",
    "datetime",
)
ITEM_FIELD_TYPES = (
    "select",
    "choice",
    "multi",
    "bool",
    "boolean",
    "number",
    "count",
    "rating",
    "text",
    "date",
    "datetime",
)
TYPE_ALIASES = {"date/time": "datetime", "date-time": "datetime"}
MAX_ATTRIBUTES = 100
MAX_TEXT = 20_000
DERIVE_MODES = ("must_match", "suggest")
DEFAULT_FROM_PATTERN = r"^meta\.[a-zA-Z_][a-zA-Z0-9_-]{0,63}$"

AttributeType = Literal[
    "select",
    "choice",
    "multi",
    "bool",
    "boolean",
    "number",
    "text",
    "count",
    "rating",
    "date",
    "datetime",
]
AttributeScope = Literal["track", "frame"]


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
        if values.get("range") is not None:
            span = values.pop("range")
            if isinstance(span, (list, tuple)) and len(span) == 2:
                values.setdefault("min", span[0])
                values.setdefault("max", span[1])
        show_if = values.get("show_if")
        if isinstance(show_if, dict) and "value" in show_if and "equals" not in show_if:
            values["show_if"] = {**show_if, "equals": show_if["value"]}
            values["show_if"] = {k: v for k, v in values["show_if"].items() if k != "value"}
        if values.get("derive") is None:
            task = (
                values.pop("from_events", None)
                or values.pop("event_task", None)
                or values.pop("events", None)
            )
            mode = values.pop("mode", None)
            must = values.pop("must_match", None)
            if task is not None:
                values["derive"] = {
                    "task": task,
                    "mode": "must_match" if must else (mode or "suggest"),
                }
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
        if self.type in ("select", "choice", "multi"):
            if not self.options:
                raise ValueError(f"A {self.type} field needs options")
            if len(set(self.options)) != len(self.options):
                raise ValueError("Options must be unique")
            if any(not option.strip() for option in self.options):
                raise ValueError("Options must not be blank")
        elif self.options:
            raise ValueError(f"Only select and multi fields have options, not {self.type}")
        if self.min is not None or self.max is not None:
            if self.type not in ("number", "count", "rating"):
                raise ValueError(f"min/max are for number, count and rating fields, not {self.type}")
            if self.min is not None and self.max is not None and self.min > self.max:
                raise ValueError("min must not be greater than max")
        if self.pattern is not None:
            if self.type != "text":
                raise ValueError("pattern is for text fields")
            try:
                re.compile(self.pattern)
            except re.error as exc:
                raise ValueError(f"pattern is not a valid regular expression: {exc}") from None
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


@dataclass(frozen=True, slots=True)
class ClassSchema:
    """A class's attribute schema, its skeleton template (keypoint tasks) and the key that picks it."""

    name: str
    attributes: tuple[AttributeDef, ...] = ()
    skeleton: Skeleton | None = None
    hotkey: str | None = None


def _number_in_range(defn: AttributeDef, number: float) -> float:
    if not math.isfinite(float(number)):
        raise ValueError("must be a finite number")
    if defn.min is not None and number < defn.min:
        raise ValueError(f"must be at least {defn.min:g}")
    if defn.max is not None and number > defn.max:
        raise ValueError(f"must be at most {defn.max:g}")
    return number


# Fields and columns compared as moments, not as text.
DATE_TYPES = frozenset({"date", "datetime"})
# What PostgreSQL takes in a timestamp; no place on Earth is past 14.
_MAX_OFFSET = timedelta(hours=16)
# The ISO 8601 spellings SQLite and PostgreSQL read as Python does; no zone means UTC.
DATE_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})?)?", re.ASCII
)


def moment_of(value: str, *, end: bool = False, tz: tzinfo = UTC) -> datetime:
    """An ISO date or date-time in UTC; ``ValueError`` when it is not one.

    Without a zone it is of ``tz``. A bare date is its first moment, or with ``end`` its last.
    """
    text = value.strip()
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if end and len(text) == 10:
        moment = datetime.combine(moment, time.max)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    try:
        return moment.astimezone(UTC)
    except OverflowError as exc:  # past year 1 or 9999 once in UTC
        raise ValueError(str(exc)) from None


def instant(value: str, *, end: bool = False) -> float:
    """:func:`moment_of` ``value`` as seconds since 1970."""
    return moment_of(value, end=end).timestamp()


def instant_or_none(value: object) -> float | None:
    """:func:`instant` of what may not be a date at all."""
    try:
        return instant(value) if isinstance(value, str) else None
    except ValueError:
        return None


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


def readable_values(values: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """``values`` stored before :func:`json_fault` refused some, as migration 0025 cleans them."""

    def clean(value: JsonValue) -> JsonValue:
        if isinstance(value, list):
            return [clean(item) for item in value]
        return readable_text(value) if isinstance(value, str) else value

    return {key: clean(value) for key, value in values.items()}


def clean_value(defn: AttributeDef, value: JsonValue) -> JsonValue:
    """Validate and normalise one value against its field; raise ``ValueError``."""
    if defn.type in ("text", "select", "choice", "multi") and (fault := json_fault(value)):
        raise ValueError(fault)
    if defn.type in ("bool", "boolean"):
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
        return value
    if defn.type in ("number", "count", "rating"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("must be a number")
        if defn.type in ("count", "rating"):
            if isinstance(value, float) and not value.is_integer():
                raise ValueError("must be a whole number")
            value = int(value)
            if defn.type == "count" and value < 0:
                raise ValueError("must be 0 or more")
            if defn.type == "rating":
                low = 1 if defn.min is None else defn.min
                high = 5 if defn.max is None else defn.max
                if not low <= value <= high:
                    raise ValueError(f"must be between {low:g} and {high:g}")
        _number_in_range(defn, float(value))
        return value
    if defn.type == "text":
        if not isinstance(value, str):
            raise ValueError("must be text")
        if len(value) > MAX_TEXT:
            raise ValueError(f"must be at most {MAX_TEXT} characters")
        if defn.pattern is not None and re.fullmatch(defn.pattern, value) is None:
            raise ValueError(f"must match {defn.pattern}")
        return value
    if defn.type == "date":
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("must be a date as YYYY-MM-DD")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"not a valid date: {exc}") from None
        return value
    if defn.type == "datetime":
        if not isinstance(value, str) or not value.strip():
            raise ValueError("must be a date-time as ISO 8601")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            instant(value)
        except ValueError as exc:
            raise ValueError(f"not a valid date-time: {exc}") from None
        if abs(parsed.utcoffset() or timedelta()) >= _MAX_OFFSET:
            raise ValueError("not a valid date-time: its offset from UTC must be under 16 hours")
        # Kept as written when every database can read it, else respelled.
        return value if DATE_TIME.fullmatch(value) else parsed.isoformat()
    if defn.type in ("select", "choice"):
        if not isinstance(value, str) or value not in defn.options:
            raise ValueError(f"must be one of {', '.join(defn.options)}")
        return value
    if defn.type == "multi":
        if not isinstance(value, (list, tuple)) or any(not isinstance(item, str) for item in value):
            raise ValueError("must be a list of choices")
        unknown = [item for item in value if item not in defn.options]
        if unknown:
            raise ValueError(f"unknown choice(s): {', '.join(unknown)}")
        return list(dict.fromkeys(value))
    raise ValueError(f"unknown field type {defn.type}")


def is_missing(defn: AttributeDef, value: JsonValue | None) -> bool:
    """Whether ``value`` leaves a field unfilled. A required bool must be checked."""
    if defn.type in ("bool", "boolean"):
        return value is not True
    if value is None:
        return True
    if defn.type in ("select", "choice", "text", "date", "datetime"):
        return value == "" or (isinstance(value, str) and not value.strip())
    if defn.type == "multi":
        return not value
    return False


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
    keys = [defn.key for defn in defs]
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        raise ValidationFailed("Field keys must be unique", keys=duplicates)
    keys_used = [defn.hotkey for defn in defs if defn.hotkey]
    repeated = sorted({key for key in keys_used if keys_used.count(key) > 1})
    if repeated:
        raise ValidationFailed("Two fields share a hotkey", hotkeys=repeated)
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
    if media is not None and media != "video":
        track = [defn.key for defn in defs if defn.scope == "track"]
        if track:
            raise ValidationFailed("Track-scoped attributes are only for video projects", attributes=track)
    return defs


def parse_attribute_schema(raw: object, *, media: str | None = None) -> list[AttributeDef]:
    """Validate a class's attribute list; ``media`` restricts track scope to video."""
    return parse_field_schema(raw, media=media)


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


def normalize_values(
    schema: Sequence[AttributeDef],
    values: Mapping[str, JsonValue] | None,
    *,
    check_unknown: bool = True,
    apply_defaults: bool = True,
    meta: Mapping[str, JsonValue] | None = None,
) -> dict[str, JsonValue]:
    """Check the values an object or item carries against its field schema.

    Empty values (null, an empty choice, an empty list or blank text) are not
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
        if raw is None:
            continue
        if defn.type in ("select", "choice", "text") and raw == "":
            continue
        if defn.type == "multi" and isinstance(raw, (list, tuple)) and len(raw) == 0:
            continue
        try:
            out[key] = clean_value(defn, raw)
        except ValueError as exc:
            raise ValidationFailed(f"Attribute {key}: {exc}", attribute=key, type=defn.type) from None
    if apply_defaults:
        for defn in schema:
            if defn.key in out:
                continue
            if defn.show_if is not None and not defn.show_if.matches(out.get(defn.show_if.field)):
                continue
            if defn.default is not None:
                try:
                    out[defn.key] = clean_value(defn, defn.default)
                except ValueError:
                    pass
            elif defn.default_from is not None and meta:
                source = defn.default_from[len("meta.") :]
                if source in meta and meta[source] is not None:
                    try:
                        out[defn.key] = clean_value(defn, meta[source])
                    except ValueError:
                        pass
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
        if defn is None or raw is None:
            continue
        if defn.type in ("select", "choice", "text") and raw == "":
            continue
        if defn.type == "multi" and isinstance(raw, (list, tuple)) and not raw:
            continue
        try:
            out[key] = clean_value(defn, raw)
        except ValueError:
            continue
    for defn in schema:
        if defn.key in out:
            continue
        if defn.show_if is not None and not defn.show_if.matches(out.get(defn.show_if.field)):
            continue
        if defn.default is not None:
            try:
                out[defn.key] = clean_value(defn, defn.default)
            except ValueError:
                continue
        elif defn.default_from is not None and meta:
            source = defn.default_from[len("meta.") :]
            if source in meta and meta[source] is not None:
                try:
                    out[defn.key] = clean_value(defn, meta[source])
                except ValueError:
                    continue
    return out


def missing_required(schema: Sequence[AttributeDef], values: Mapping[str, JsonValue] | None) -> list[str]:
    """The keys of required fields an object leaves unfilled."""
    current = values or {}
    return [defn.key for defn in schema if defn.required and is_missing(defn, current.get(defn.key))]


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


# ----------------------------------------------------------------- filters
def _bool_filter(raw: str) -> bool:
    lowered = raw.strip().lower()
    if lowered in ("true", "1", "yes", "on"):
        return True
    if lowered in ("false", "0", "no", "off"):
        return False
    raise ValidationFailed("A bool attribute filters on true or false", value=raw)


def _condition_for(
    column: ColumnElement[Any], defn: AttributeDef, raw: str, dialect: str
) -> ColumnElement[bool]:
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import JSONB

        base = cast(column, JSONB)
        value = base.op("->")(defn.key)
        kind = func.jsonb_typeof(value)
        if defn.type == "multi":
            return and_(kind == "array", func.jsonb_exists(value, raw))
        if defn.type in ("bool", "boolean"):
            wanted = "true" if _bool_filter(raw) else "false"
            return and_(kind == "boolean", base.op("->>")(defn.key) == wanted)
        if defn.type in ("number", "count", "rating"):
            try:
                number = float(raw)
            except ValueError:
                raise ValidationFailed("A number attribute filters on a number", value=raw) from None
            guarded = case((kind == "number", base.op("->>")(defn.key)), else_=None)
            return cast(guarded, Float) == number
        return and_(kind == "string", base.op("->>")(defn.key) == raw)

    path = f'$."{defn.key}"'
    extracted = func.json_extract(column, path)
    kind = func.json_type(column, path)
    if defn.type == "multi":
        each = func.json_each(column, path).table_valued("value").alias("vf_attr")
        return and_(kind == "array", exists(select(1).select_from(each).where(each.c.value == raw)))
    if defn.type in ("bool", "boolean"):
        return and_(kind.in_(("true", "false")), extracted == (1 if _bool_filter(raw) else 0))
    if defn.type in ("number", "count", "rating"):
        try:
            number = float(raw)
        except ValueError:
            raise ValidationFailed("A number attribute filters on a number", value=raw) from None
        guarded = case((kind.in_(("integer", "real")), extracted), else_=None)
        return cast(guarded, Float) == number
    return and_(kind == "text", extracted == raw)


def attribute_conditions(
    column: ColumnElement[Any],
    filters: Sequence[tuple[str, str]],
    defs_by_key: Mapping[str, Sequence[AttributeDef]],
    dialect: str,
) -> list[ColumnElement[bool]]:
    """Compile ``(key, text)`` attribute filters into SQL conditions on ``column``.

    A key may be declared with different types by different classes; each
    declaration the filter value fits is OR-ed, and the filters are AND-ed.
    """
    conditions: list[ColumnElement[bool]] = []
    for key, raw in filters:
        defs = list(defs_by_key.get(key, ()))
        if not defs:
            raise ValidationFailed("Unknown attribute filter", attribute=key, known=sorted(defs_by_key))
        alternatives: list[ColumnElement[bool]] = []
        failure: ValidationFailed | None = None
        for defn in defs:
            try:
                alternatives.append(_condition_for(column, defn, raw, dialect))
            except ValidationFailed as exc:
                failure = exc
        if not alternatives:
            assert failure is not None
            raise failure
        chosen = alternatives[0] if len(alternatives) == 1 else or_(*alternatives)
        conditions.append(column.is_not(None) & chosen)
    return conditions
