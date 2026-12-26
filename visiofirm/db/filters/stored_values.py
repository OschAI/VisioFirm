"""Rules on values stored as JSON by key: an image's answers to the item fields, and its metadata."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import false, func, or_, select
from sqlalchemy.sql import ColumnElement

from visiofirm.db.filters.comparisons import (
    MomentTest,
    NumberTest,
    Present,
    TextTest,
    moment_condition,
    number_condition,
    text_condition,
)
from visiofirm.db.filters.json_values import json_value
from visiofirm.db.tables import image, item_response

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope


@dataclass(frozen=True, slots=True)
class AsNumber:
    test: NumberTest


@dataclass(frozen=True, slots=True)
class AsMoment:
    """A stored date or date-time, whatever zone it was written in, as seconds since 1970."""

    test: MomentTest


@dataclass(frozen=True, slots=True)
class AsText:
    test: TextTest


@dataclass(frozen=True, slots=True)
class IsBool:
    wanted: bool


@dataclass(frozen=True, slots=True)
class HasAny:
    """A list of texts has one of these."""

    texts: tuple[str, ...]


ValueTest = Present | AsNumber | AsMoment | AsText | IsBool | HasAny


@dataclass(frozen=True, slots=True)
class FieldIs:
    """The team's final answer to an item field."""

    key: str
    test: ValueTest

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return (
            select(item_response.c.id)
            .where(
                item_response.c.image_id == image.c.id,
                item_response.c.set_id == 0,
                _passes(item_response.c["values"], self.key, self.test),
            )
            .exists()
        )


@dataclass(frozen=True, slots=True)
class MetaIs:
    key: str
    test: ValueTest

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return func.coalesce(_passes(image.c.meta, self.key, self.test), false())


def _passes(column: ColumnElement[str | None], key: str, test: ValueTest) -> ColumnElement[bool]:
    """The value under ``key`` of the JSON object in ``column`` passes ``test``."""
    value = json_value(column, key)
    if isinstance(test, Present):
        return value.present()
    if isinstance(test, HasAny):
        return or_(false(), *(value.has(text) for text in test.texts))
    if isinstance(test, IsBool):
        return value.is_bool(test.wanted)
    if isinstance(test, AsMoment):
        return moment_condition(value.moment(), test.test)
    if isinstance(test, AsNumber):
        return number_condition(value.number(), test.test)
    return text_condition(value.text(), test.test)
