"""The rule on a custom column, asked of the values stored for it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import and_, func, or_, select
from sqlalchemy.sql import ColumnElement

from visiofirm.db.columns.items import ItemKind
from visiofirm.db.filters.comparisons import (
    Contains,
    Present,
    like_literal,
    moment_condition,
    number_condition,
    text_condition,
)
from visiofirm.db.filters.stored_values import AsMoment, AsNumber, AsText
from visiofirm.db.tables import column_value, image, video

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope


@dataclass(frozen=True, slots=True)
class Listed:
    """One of the choices that a column shows with commas between them."""

    choice: str


@dataclass(frozen=True, slots=True)
class ColumnIs:
    column_id: int
    # A date is stored as its moment, in the same place as a number.
    test: Present | AsNumber | AsMoment | AsText | Listed
    items: ItemKind = "image"

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        of_item = (
            column_value.c.image_id == image.c.id
            if self.items == "image"
            else column_value.c.video_id == video.c.id
        )
        return (
            select(column_value.c.id)
            .where(column_value.c.column_id == self.column_id, of_item, self._passes())
            .exists()
        )

    def _passes(self) -> ColumnElement[bool]:
        num, text = column_value.c.num, column_value.c.text
        if isinstance(self.test, Present):
            return or_(num.is_not(None), text.is_not(None))
        if isinstance(self.test, Listed):
            return and_(text.is_not(None), _listed(func.lower(text), self.test.choice.lower()))
        if isinstance(self.test, AsMoment):
            return moment_condition(num, self.test.test)
        if isinstance(self.test, AsNumber):
            return number_condition(num, self.test.test)
        found = text_condition(text, self.test.test)
        return and_(text.is_not(None), found) if isinstance(self.test.test, Contains) else found


def _listed(shown: ColumnElement[str], choice: str) -> ColumnElement[bool]:
    escaped = like_literal(choice)
    return or_(
        shown == choice,
        shown.like(f"{escaped}, %", escape="\\"),
        shown.like(f"%, {escaped}", escape="\\"),
        shown.like(f"%, {escaped}, %", escape="\\"),
    )
