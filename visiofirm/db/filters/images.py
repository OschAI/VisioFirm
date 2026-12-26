"""Rules on the image itself: its file, its place in the workflow, and what people said of it."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from sqlalchemy import and_, case, false, func, or_, select, true
from sqlalchemy.sql import ColumnElement

from visiofirm.db.engine import among
from visiofirm.db.filters.comparisons import (
    Between,
    Compare,
    Contains,
    NumberTest,
    OneOf,
    Present,
    compared,
    number_condition,
    text_condition,
)
from visiofirm.db.tables import annotation, annotation_flag, image, image_comment

if TYPE_CHECKING:
    from visiofirm.db.records import ImageStatusName
    from visiofirm.db.scope import ProjectScope

Dimension = Literal["width", "height", "area", "min_side", "max_side"]


@dataclass(frozen=True, slots=True)
class IsImage:
    """By its id."""

    test: NumberTest

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return number_condition(image.c.id, self.test)


@dataclass(frozen=True, slots=True)
class SimilarImages:
    """What a search by likeness found, each with its score, the most alike first. It may be thousands, or none."""

    scores: tuple[tuple[int, float], ...]

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return among(image.c.id, [image_id for image_id, _score in self.scores]) if self.scores else false()


@dataclass(frozen=True, slots=True)
class FileName:
    test: Present | OneOf[str] | Contains

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        if isinstance(self.test, Present):
            return true()
        folder = str((scope.root / "images").resolve())
        return text_condition(func.substr(image.c.path, len(folder) + 2), self.test)


@dataclass(frozen=True, slots=True)
class ImageSize:
    dimension: Dimension
    test: NumberTest

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return number_condition(_size(self.dimension), self.test)


def _size(dimension: Dimension) -> ColumnElement[int]:
    width, height = image.c.width, image.c.height
    match dimension:
        case "width":
            return width
        case "height":
            return height
        case "area":
            return width * height
        case "min_side":
            return case((width < height, width), else_=height)
        case "max_side":
            return case((width > height, width), else_=height)


@dataclass(frozen=True, slots=True)
class UpdatedAt:
    """When the image last changed, or that it ever did."""

    test: Present | Compare[datetime] | Between[datetime]

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        changed = image.c.updated_at.is_not(None)
        if isinstance(self.test, Present):
            return changed
        return and_(changed, compared(image.c.updated_at, self.test))


@dataclass(frozen=True, slots=True)
class InSplit:
    """In one of these splits of the dataset, or in any."""

    names: tuple[str, ...] | None

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        assigned = image.c.split.is_not(None)
        return assigned if self.names is None else and_(assigned, image.c.split.in_(self.names))


# --------------------------------------------------------------- the workflow
@dataclass(frozen=True, slots=True)
class HasStatus:
    """In one of these buckets of the browser."""

    names: tuple[ImageStatusName, ...]

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return or_(false(), *(status_condition(name) for name in self.names))


def status_condition(status: ImageStatusName) -> ColumnElement[bool]:
    def has(condition: ColumnElement[bool]) -> ColumnElement[bool]:
        return select(annotation.c.id).where(annotation.c.image_id == image.c.id, condition).exists()

    human = annotation.c.confidence.is_(None)
    done = or_(has(human), image.c.reviewed_at.is_not(None))
    if status == "done":
        return done
    if status == "pre_annotated":
        return and_(~done, has(~human))
    return and_(~done, ~has(~human))


@dataclass(frozen=True, slots=True)
class InStage:
    """In one of these stages of the workflow, or in any."""

    stages: tuple[str, ...] | None

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return image.c.stage.is_not(None) if self.stages is None else image.c.stage.in_(self.stages)


@dataclass(frozen=True, slots=True)
class ReviewedBy:
    """Approved by one of these people, or by anyone."""

    user_ids: tuple[int, ...] | None

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        reviewer = image.c.reviewed_by
        reviewed = reviewer.is_not(None)
        return reviewed if self.user_ids is None else and_(reviewed, reviewer.in_(self.user_ids))


@dataclass(frozen=True, slots=True)
class Agreement:
    """How far people agree on the image, or people and the model; without a test, that it is known."""

    test: NumberTest | None
    with_model: bool = False

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        score = image.c.agreement_ai if self.with_model else image.c.agreement
        known = score.is_not(None)
        return known if self.test is None else and_(known, number_condition(score, self.test))


# --------------------------------------------------------------- what is said
@dataclass(frozen=True, slots=True)
class OpenComments:
    """How many threads of one kind, or of either, are not resolved."""

    test: NumberTest
    kind: Literal["comment", "issue"] | None = None

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return number_condition(open_comments(self.kind), self.test)


def open_comments(kind: Literal["comment", "issue"] | None = None) -> ColumnElement[int]:
    where = [
        image_comment.c.image_id == image.c.id,
        image_comment.c.parent_id.is_(None),
        image_comment.c.resolved_at.is_(None),
    ]
    if kind is not None:
        where.append(image_comment.c.kind == kind)
    return select(func.count(image_comment.c.id)).where(*where).scalar_subquery()


@dataclass(frozen=True, slots=True)
class HasOpenFlag:
    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        return (
            select(annotation_flag.c.id)
            .where(annotation_flag.c.image_id == image.c.id, annotation_flag.c.resolved_at.is_(None))
            .exists()
        )
