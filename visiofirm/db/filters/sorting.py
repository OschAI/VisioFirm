"""The orders of the image browser, and the cursor that says where a page of one ended."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import JSON, Connection, Float, Integer, and_, cast, func, literal, or_, select
from sqlalchemy.sql import ColumnElement, Select

from visiofirm.core.fields import DATE_TYPES
from visiofirm.db.columns.definitions import NUMERIC_FORMATS, project_columns
from visiofirm.db.engine import get_engine
from visiofirm.db.filters.comparisons import Expression
from visiofirm.db.filters.images import SimilarImages, open_comments
from visiofirm.db.filters.objects import MEAN_UNCERTAINTY, object_count
from visiofirm.db.filters.tree import Rule, RuleGroup
from visiofirm.db.records import ImageFilter, ImageOrder, ImageRow
from visiofirm.db.scope import AnyTable, ProjectScope
from visiofirm.db.tables import annotation, column_value, image
from visiofirm.errors import ValidationFailed

SortValue = float | str | datetime | None
_ValueType = Literal["float", "str", "datetime", "int"]


@dataclass(frozen=True, slots=True)
class SortSpec:
    """A resolved sort: its SQL expression, direction and how the cursor stores its value.

    A value that is worked out from other rows (``looked_up``) is a look per image through an index. Worked out for
    all images at once and joined, it takes minutes on PostgreSQL while that has not counted a project just imported.
    """

    expression: Expression
    descending: bool
    kind: Literal["id", "name", "value"]
    value_type: _ValueType = "float"
    looked_up: bool = False
    source: AnyTable = image

    def of(self, where: Sequence[ColumnElement[bool]]) -> Sortable:
        """The images that fulfil ``where``, each with its value."""
        chosen = select(image.c.id, self.expression.label("value")).select_from(self.source).where(*where)
        if not self.looked_up:  # an index may have it in order: the images are read only as far as needed
            columns = chosen.selected_columns
            return Sortable(chosen, columns["id"], columns["value"])
        # Once per image, however often a condition names it.
        valued = chosen.cte("valued").prefix_with("MATERIALIZED")
        return Sortable(select(valued.c.id, valued.c.value), valued.c.id, valued.c.value)


@dataclass(frozen=True, slots=True)
class Sortable:
    """Images by ``id`` and ``value``: the statement that lists them, and the two to order and narrow it by."""

    listed: Select[int, object]
    image_id: ColumnElement[object]
    value: ColumnElement[object]


# ------------------------------------------------------------------ the orders
BEST_FIRST = "-similarity"


def order_of(f: ImageFilter, asked: ImageOrder | None) -> ImageOrder:
    """The order asked for; without one the best match first where a rule says how alike images are, else by id."""
    return asked or ("id" if _likeness(f.rules) is None else BEST_FIRST)


def _likeness(rules: Rule | None) -> SimilarImages | None:
    """The only similarity rule of a filter; none if there are several, or if it is denied."""
    found = _similarity_rules(rules, denied=False)
    return found[0] if len(found) == 1 else None


def _similarity_rules(rule: Rule | None, *, denied: bool) -> list[SimilarImages | None]:
    if isinstance(rule, SimilarImages):
        return [None if denied else rule]
    if not isinstance(rule, RuleGroup):
        return []
    denied = denied or rule.op == "not"
    return [found for each in rule.rules for found in _similarity_rules(each, denied=denied)]


def resolve_sort(conn: Connection, scope: ProjectScope, order: ImageOrder, f: ImageFilter) -> SortSpec:
    """Turn an order token into SQL; refuses unknown or unsortable orders."""
    descending = order.startswith("-")
    token = order[1:] if descending else order
    if token == "id":
        return SortSpec(image.c.id, descending, "id", "int")
    if token == "name":
        return SortSpec(image.c.path, descending, "name", "str")
    if order.startswith("col:-"):
        return _by_column(conn, scope, order.removeprefix("col:-"), descending=True)
    if token.startswith("col:"):
        return _by_column(conn, scope, token.removeprefix("col:"), descending=descending)
    if token in _OF_IMAGE:
        stored, value_type = _OF_IMAGE[token]
        return SortSpec(stored, descending, "value", value_type)
    if token in _OF_PREDICTIONS:
        return SortSpec(_of_predictions(scope, _OF_PREDICTIONS[token]), descending, "value", looked_up=True)
    if token == "objects":
        return SortSpec(object_count(scope, predictions=False), descending, "value", "int", looked_up=True)
    if token == "similarity":
        return _by_likeness(_likeness(f.rules), descending=descending)
    if token == "comments":
        return SortSpec(open_comments(), descending, "value", "int", looked_up=True)
    raise ValidationFailed("Unknown sort order", order=order)


_LOWEST = func.min(annotation.c.confidence)
_HIGHEST = func.max(annotation.c.confidence)
_OF_PREDICTIONS: dict[str, ColumnElement[float]] = {
    "min_confidence": _LOWEST,
    "confidence_min": _LOWEST,
    "max_confidence": _HIGHEST,
    "confidence_max": _HIGHEST,
    "confidence": _HIGHEST,
    "uncertainty": MEAN_UNCERTAINTY,
}
_OF_IMAGE: dict[str, tuple[Expression, _ValueType]] = {
    "updated": (image.c.updated_at, "datetime"),
    "agreement": (image.c.agreement, "float"),
    "agreement_ai": (image.c.agreement_ai, "float"),
}


def _of_predictions(scope: ProjectScope, value: ColumnElement[float]) -> ColumnElement[float]:
    predictions = (
        annotation.c.image_id == image.c.id,
        scope.in_scope(annotation),
        annotation.c.confidence.is_not(None),
    )
    return select(value).where(*predictions).scalar_subquery()


def _by_likeness(alike: SimilarImages | None, *, descending: bool) -> SortSpec:
    if alike is None:
        raise ValidationFailed(
            "The order similarity needs a filter with one similarity rule, not under a not"
        )
    # One parameter, however many they are.
    scores = literal({str(image_id): score for image_id, score in alike.scores}, JSON())
    each = func.json_each if get_engine().dialect.name == "sqlite" else func.json_each_text
    listed = each(scores).table_valued("key", "value")
    columns = (cast(listed.c.key, Integer).label("id"), cast(listed.c.value, Float).label("score"))
    # Materialized: SQLite gives it an index, and does not read the list again for each image.
    found = select(*columns).cte("alike").prefix_with("MATERIALIZED")
    source = image.outerjoin(found, found.c.id == image.c.id)
    return SortSpec(found.c.score, descending, "value", source=source)


def _by_column(conn: Connection, scope: ProjectScope, key: str, *, descending: bool) -> SortSpec:
    column = next((c for c in project_columns(conn, scope) if c.key == key), None)
    if column is None:
        raise ValidationFailed("Unknown sort column", column=key)
    if not column.sortable:
        raise ValidationFailed("This column is not sortable", column=key)
    numeric = column.format in NUMERIC_FORMATS | DATE_TYPES
    stored = column_value.c.num if numeric else column_value.c.text
    of_image = (column_value.c.image_id == image.c.id, column_value.c.column_id == column.id)
    value = select(stored).where(*of_image).scalar_subquery()
    return SortSpec(value, descending, "value", "float" if numeric else "str", looked_up=True)


# ----------------------------------------------------------------- the cursors
def cursor_of(row: ImageRow, order: ImageOrder) -> str:
    """Where a page that ends with ``row`` ends."""
    if order in ("id", "-id"):
        return str(row.image_id)
    if order in ("name", "-name"):  # the stored path is absolute and must not leave the server
        return Path(row.path).name
    payload = json.dumps({"v": row.sort_value, "id": row.image_id}, separators=(",", ":"))
    return base64.urlsafe_b64encode(payload.encode()).decode()


def after_cursor(
    spec: SortSpec, images: Sortable, cursor: str, path_of: Callable[[str], str]
) -> ColumnElement[bool]:
    """The images that come after ``cursor``; ``path_of`` gives the stored path of a listed name."""
    if spec.kind == "name":
        path = path_of(cursor)
        return image.c.path < path if spec.descending else image.c.path > path
    try:
        if spec.kind == "id":
            image_id = int(cursor)
            return image.c.id < image_id if spec.descending else image.c.id > image_id
        payload = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
        value = cursor_typed(payload.get("v"), spec.value_type)
        image_id = int(payload["id"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValidationFailed("Invalid page cursor", after=cursor) from None
    expr = images.value
    if value is None:
        return and_(expr.is_(None), images.image_id > image_id)
    further = expr < value if spec.descending else expr > value
    return or_(expr.is_(None), or_(further, and_(expr == value, images.image_id > image_id)))


def cursor_value(stored: SortValue, value_type: _ValueType) -> float | str | None:
    """A sort value in JSON form, for the page cursor."""
    if stored is None:
        return None
    if isinstance(stored, datetime):
        return stored.isoformat()
    if value_type == "int":
        return int(stored)
    return float(stored) if value_type == "float" else str(stored)


def cursor_typed(value: JsonValue, value_type: _ValueType) -> SortValue:
    """The inverse of :func:`cursor_value`."""
    if value is None:
        return None
    if isinstance(value, (list, dict)):
        raise TypeError("a sort value is a number or a text")
    if value_type == "datetime":
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if value_type == "int":
        return int(value)
    return float(value) if value_type == "float" else str(value)
