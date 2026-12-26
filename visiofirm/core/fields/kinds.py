"""The types a field can have, and which of them are treated alike."""

from __future__ import annotations

from typing import Literal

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
TYPE_ALIASES = {"date/time": "datetime", "date-time": "datetime"}

# Two spellings of one type each.
CHOICE_TYPES = frozenset({"select", "choice"})
BOOL_TYPES = frozenset({"bool", "boolean"})
NUMBER_TYPES = frozenset({"number", "count", "rating"})
# Fields and columns compared as moments, not as text.
DATE_TYPES = frozenset({"date", "datetime"})
