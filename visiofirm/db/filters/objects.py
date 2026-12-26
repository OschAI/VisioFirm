"""Rules on what is drawn on an image: people's objects, and the predictions among them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Float, and_, cast, false, func, or_, select
from sqlalchemy.sql import ColumnElement

from visiofirm.db.filters.comparisons import (
    Compare,
    Contains,
    NumberTest,
    Present,
    contains,
    like_literal,
    number_condition,
    text_condition,
)
from visiofirm.db.tables import annotation, annotation_set, image, video_track

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope

# Of an image's predictions; people's objects have no confidence and do not count. Summed in whole billionths: the
# last digit of a sum of floats follows the order its rows are read in, and two queries would differ in it.
_BILLIONTHS = cast(func.round((1 - func.abs(2 * annotation.c.confidence - 1)) * 1e9), BigInteger)
MEAN_UNCERTAINTY = cast(func.sum(_BILLIONTHS), Float) / (
    cast(func.count(annotation.c.confidence), Float) * 1e9
)


def has_object(
    scope: ProjectScope, *conditions: ColumnElement[bool], task_id: int | None = None
) -> ColumnElement[bool]:
    """The image has an annotation, or a prediction, that fulfils these; of one task if it is named."""
    where = [annotation.c.image_id == image.c.id, scope.in_scope(annotation)]
    if task_id is not None:
        where.append(annotation.c.task_id == task_id)
    return select(annotation.c.id).where(*where, *conditions).exists()


@dataclass(frozen=True, slots=True)
class HasClass:
    """An object of one of these classes, or of any."""

    names: tuple[str, ...] | None
    task_id: int | None = None

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        label = annotation.c.label
        found = label.is_not(None) if self.names is None else label.in_(self.names)
        return has_object(scope, found, task_id=self.task_id)


@dataclass(frozen=True, slots=True)
class HasOrigin:
    """An object whose origin has one of these patterns in it, ``*`` for anything, or one whose origin is known."""

    patterns: tuple[str, ...] | None
    task_id: int | None = None
    literal: bool = False  # ``*`` is a character like any other

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        origin = annotation.c.origin
        found: ColumnElement[bool]
        if self.patterns is None:
            found = origin.is_not(None)
        elif self.literal:
            found = or_(false(), *(contains(origin, part) for part in self.patterns))
        else:
            found = or_(false(), *(origin_like(pattern) for pattern in self.patterns))
        return has_object(scope, found, task_id=self.task_id)


def origin_like(pattern: str) -> ColumnElement[bool]:
    """A part of the origin, as a file name is searched, where ``*`` stands for anything: ``model:yolo`` finds every
    YOLO weight's. What accepts, deletes or changes objects takes the whole origin instead: ``AnnotationScope``."""
    wanted = like_literal(pattern.lower()).replace("*", "%")
    return func.lower(annotation.c.origin).like(f"%{wanted}%", escape="\\")


@dataclass(frozen=True, slots=True)
class HasText:
    """An object with a transcription."""

    test: Present | Compare[str] | Contains
    task_id: int | None = None

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        text = annotation.c.text
        if isinstance(self.test, Present):
            return has_object(scope, text.is_not(None), task_id=self.task_id)
        found = text_condition(text, self.test)
        if isinstance(self.test, Contains):
            found = and_(text.is_not(None), found)
        return has_object(scope, found, task_id=self.task_id)


@dataclass(frozen=True, slots=True)
class IsOnTrack:
    """An object on a video track with one of these class names, or on any."""

    labels: tuple[str, ...] | None
    task_id: int | None = None

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        track_id = annotation.c.track_id
        if self.labels is None:
            found = track_id.is_not(None)
        else:
            found = track_id.in_(select(video_track.c.id).where(video_track.c.label.in_(self.labels)))
        return has_object(scope, found, task_id=self.task_id)


@dataclass(frozen=True, slots=True)
class HasPrediction:
    """A prediction, whatever its confidence or with one that passes ``confidence``."""

    confidence: NumberTest | None = None
    task_id: int | None = None

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        found: list[ColumnElement[bool]] = [annotation.c.confidence.is_not(None)]
        if self.confidence is not None:
            found.append(number_condition(annotation.c.confidence, self.confidence))
        return has_object(scope, *found, task_id=self.task_id)


@dataclass(frozen=True, slots=True)
class ObjectCount:
    """How many annotations the image has, or how many predictions."""

    test: NumberTest
    predictions: bool = False

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return number_condition(object_count(scope, predictions=self.predictions), self.test)


def object_count(scope: ProjectScope, *, predictions: bool) -> ColumnElement[int]:
    confidence = annotation.c.confidence
    return (
        select(func.count(annotation.c.id))
        .where(
            annotation.c.image_id == image.c.id,
            scope.in_scope(annotation),
            confidence.is_not(None) if predictions else confidence.is_(None),
        )
        .scalar_subquery()
    )


@dataclass(frozen=True, slots=True)
class AnnotatedBy:
    """One of these people drew on the image, or has an annotation of their own of it."""

    user_ids: tuple[int, ...]

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        drew = select(annotation.c.id).where(
            annotation.c.image_id == image.c.id,
            annotation.c.confidence.is_(None),
            annotation.c.user_id.in_(self.user_ids),
        )
        own = select(annotation_set.c.id).where(
            annotation_set.c.image_id == image.c.id, annotation_set.c.owner_id.in_(self.user_ids)
        )
        return or_(drew.exists(), own.exists())
