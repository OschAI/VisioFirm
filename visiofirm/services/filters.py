"""The image browser's structured filter (``filter=`` JSON), read into a tree of rules.

    {"op": "and", "rules": [
        {"key": "class", "op": "eq", "value": "car"},
        {"op": "or", "rules": [
            {"key": "confidence", "op": "gte", "value": 0.7},
            {"key": "attribute", "name": "occluded", "op": "exists", "value": False},
        ]},
        {"key": "updated", "op": "between", "value": ["2026-01-01", "2026-01-31"], "tz": "Europe/Paris"},
    ]}

:mod:`visiofirm.services.filter_rules` checks the rules against the project. The image page, counts,
position and bulk "all matching" actions all filter with the result, so they agree by construction.
"""

from __future__ import annotations

import json

from pydantic import TypeAdapter, ValidationError

from visiofirm.errors import ValidationFailed
from visiofirm.schemas.filters import FilterGroup, FilterNode, FilterRule


def parse_filter_param(raw: str) -> FilterNode:
    """Parse one ``filter=`` value given as JSON."""
    text = raw.strip()
    if not text:
        raise ValidationFailed("An empty filter")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationFailed("filter must be JSON (a filter tree)", filter=raw[:200]) from exc
    return parse_filter_data(data)


def parse_filter_data(data: object) -> FilterNode:
    """Validate a filter tree from JSON data."""
    data = _normalise_tree(data)
    try:
        return _NODE.validate_python(data)
    except ValidationError as exc:
        raise ValidationFailed(
            "Invalid filter tree", errors=exc.errors(include_url=False, include_context=False)
        ) from None


_NODE: TypeAdapter[FilterRule | FilterGroup] = TypeAdapter(FilterNode)


def _normalise_tree(data: object) -> object:
    """Accept ``{"and": [...]}`` / ``{"or": [...]}`` and bare lists as shorthand."""
    if isinstance(data, list):
        return {"op": "and", "rules": [_normalise_tree(item) for item in data]}
    if not isinstance(data, dict):
        return data
    for name in ("and", "or", "not"):
        if name in data and "rules" not in data and "key" not in data:
            rest = {k: v for k, v in data.items() if k != name}
            if rest:
                raise ValidationFailed("A filter group takes only op and rules", keys=sorted(rest))
            children = data[name]
            if not isinstance(children, list):
                raise ValidationFailed("A filter group's rules must be a list", op=name)
            return {"op": name, "rules": [_normalise_tree(item) for item in children]}
    if "rules" in data and isinstance(data["rules"], list):
        return {
            **data,
            "op": data.get("op", "and"),
            "rules": [_normalise_tree(item) for item in data["rules"]],
        }
    return data
