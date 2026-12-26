"""The shared field engine: typed fields and their validation.

Object attributes and item fields are the same thing: a named,
typed value with a small schema. One definition lives here so both share the
types and the value checks; :mod:`visiofirm.db.field_conditions` filters on the
stored JSON.

Fields are::

    {key, type, options, default, required, scope: track|frame, hotkey, ...}

Object attributes and item fields share the engine: ``select`` (alias
``choice``), ``multi``, ``bool`` (alias ``boolean``), ``number``, ``count``,
``rating``, ``text``, ``date`` and ``datetime``. Item fields add ``min``,
``max``, ``pattern``, ``tolerance``, ``show_if``, ``group``, ``default_from``
and ``derive`` (a count derived from a video task's events).

An attribute schema is a class's list of fields; its values are a JSON object
on the annotation, keyed by field key. Item fields have one JSON object per
item (and annotation set).
"""

from visiofirm.core.fields.cleaning import clean_value
from visiofirm.core.fields.definitions import AttributeDef, ClassSchema, DeriveEvents, ShowIf
from visiofirm.core.fields.kinds import DATE_TYPES
from visiofirm.core.fields.moments import DATE_TIME, instant, instant_or_none, moment_of
from visiofirm.core.fields.readable import (
    is_nested_over,
    json_fault,
    readable_json,
    readable_text,
    readable_values,
)
from visiofirm.core.fields.schema import parse_attribute_schema, parse_field_schema
from visiofirm.core.fields.storage import (
    dump_attribute_schema,
    dump_values,
    load_attribute_schema,
    load_values,
)
from visiofirm.core.fields.values import (
    fill_defaults,
    is_empty,
    missing_required,
    normalize_values,
    reconcile_values,
)

__all__ = [
    "AttributeDef",
    "ClassSchema",
    "DATE_TIME",
    "DATE_TYPES",
    "DeriveEvents",
    "ShowIf",
    "clean_value",
    "dump_attribute_schema",
    "dump_values",
    "fill_defaults",
    "instant",
    "instant_or_none",
    "is_empty",
    "is_nested_over",
    "json_fault",
    "load_attribute_schema",
    "load_values",
    "missing_required",
    "moment_of",
    "normalize_values",
    "parse_attribute_schema",
    "parse_field_schema",
    "readable_json",
    "readable_text",
    "readable_values",
    "reconcile_values",
]
