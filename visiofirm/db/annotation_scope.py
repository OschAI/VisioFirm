"""Which annotations a read or a write is about, and the conditions that say so."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Connection, select
from sqlalchemy.sql import ColumnElement

from visiofirm.db.engine import among, atomic, connection
from visiofirm.db.filters.comparisons import like_literal
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, frame
from visiofirm.domain import AnnotationHead
from visiofirm.errors import IncompleteScope, NotFound, ValidationFailed

Kind = Literal["all", "annotations", "predictions"]
Conditions = list[ColumnElement[bool]]


@dataclass(frozen=True, slots=True)
class AnnotationScope:
    """Which of a project's annotations: those that every filter given matches; ``None`` is no filter."""

    # Above 0 it leaves out what a person drew or accepted, which has none. Never None: an accept or a
    # discard that lost its threshold on the way fails, and does not take every proposal.
    min_confidence: float = 0.0
    video_id: int | None = None
    image_ids: Sequence[int] | None = None
    annotation_ids: Sequence[int] | None = None
    origin: str | None = None  # "*" is a wildcard
    labels: Sequence[str] | None = None
    run_id: str | None = None
    max_confidence: float | None = None
    frame_range: tuple[int, int] | None = None  # of the video, both ends included
    user_id: int | None = None

    def __post_init__(self) -> None:
        if self.frame_range is None:
            return
        start, end = self.frame_range
        if self.video_id is None:
            raise IncompleteScope("Say which video these frames are of", start_frame=start, end_frame=end)
        if start > end:
            raise ValidationFailed("frame range start exceeds end", start=start, end=end)


def matching(scope: ProjectScope, wanted: AnnotationScope, kind: Kind) -> Conditions:
    """The rows ``wanted`` asks for: model proposals, accepted annotations, or both."""
    conditions = _filters(scope, wanted)
    if wanted.min_confidence > 0:
        conditions.append(annotation.c.confidence >= wanted.min_confidence)
    if kind == "predictions":
        conditions.append(annotation.c.confidence.is_not(None))
    elif kind == "annotations":
        conditions.append(annotation.c.confidence.is_(None))
    elif kind != "all":
        raise ValidationFailed("kind is predictions, annotations or all", kind=kind)
    return conditions


def proposals(scope: ProjectScope, wanted: AnnotationScope) -> Conditions:
    """The model proposals ``wanted`` asks for."""
    return [
        annotation.c.confidence.is_not(None),
        annotation.c.confidence >= wanted.min_confidence,
        *_filters(scope, wanted),
    ]


def _filters(scope: ProjectScope, wanted: AnnotationScope) -> Conditions:
    """Every filter but the least confidence."""
    conditions = [scope.owned(), scope.in_scope(annotation)]
    if wanted.image_ids is not None:
        conditions.append(among(annotation.c.image_id, wanted.image_ids))
    if wanted.annotation_ids is not None:
        conditions.append(among(annotation.c.id, wanted.annotation_ids))
    if wanted.labels is not None:
        conditions.append(annotation.c.label.in_(list(wanted.labels)))
    if wanted.origin is not None:
        pattern = like_literal(wanted.origin).replace("*", "%")
        conditions.append(annotation.c.origin.like(pattern, escape="\\"))
    if wanted.run_id is not None:
        conditions.append(annotation.c.run_id == wanted.run_id)
    if wanted.max_confidence is not None:
        conditions.append(annotation.c.confidence <= wanted.max_confidence)
    if wanted.user_id is not None:
        conditions.append(annotation.c.user_id == wanted.user_id)
    if wanted.video_id is not None:
        frames = select(frame.c.image_id).where(frame.c.video_id == wanted.video_id)
        if wanted.frame_range is not None:
            frames = frames.where(frame.c.frame_number.between(*wanted.frame_range))
        conditions.append(annotation.c.image_id.in_(frames))
    return conditions


def heads(conditions: Conditions) -> list[AnnotationHead]:
    """What a bulk change needs of the rows it is about, in the order of their ids."""
    statement = select(
        annotation.c.id,
        annotation.c.image_id,
        annotation.c.task_id,
        annotation.c.track_id,
        annotation.c.label,
        annotation.c.confidence,
        annotation.c.origin,
        annotation.c.attributes,
    )
    with connection() as conn:
        rows = conn.execute(statement.where(*conditions).order_by(annotation.c.id))
        return [AnnotationHead(*row) for row in rows]


def images_of(conn: Connection, conditions: Iterable[ColumnElement[bool]]) -> list[int]:
    """The images that have any of these annotations."""
    return list(conn.execute(select(annotation.c.image_id).where(*conditions).distinct()).scalars())


@contextmanager
def saving(
    scope: ProjectScope, image_ids: Collection[int | None], *, held: Collection[int] | None = None
) -> Iterator[Connection]:
    """A transaction that changes annotations of these images: it holds them, and they follow the change.

    ``held`` are those its caller's transaction holds already, so that they are not asked for again.
    """
    with atomic(), connection() as conn:
        wanted = {image_id for image_id in image_ids if image_id is not None}
        held = scope.hold_images(conn, wanted) if held is None else wanted.intersection(held)
        gone = wanted.difference(held)
        if gone:
            raise NotFound("Image not found in project", image_id=min(gone))
        yield conn
        _follow(conn, scope, held)


@contextmanager
def changing(scope: ProjectScope, conditions: Conditions) -> Iterator[tuple[Connection, Conditions]]:
    """The same for the images that have any of these annotations, and which of them to change.

    Those are the ones there once the images are held. What another image got meanwhile counts as added
    after the change.
    """
    with atomic(), connection() as conn:
        held = scope.hold_images(conn, images_of(conn, conditions))
        yield conn, [*conditions, among(annotation.c.image_id, held)]
        _follow(conn, scope, held)


def _follow(conn: Connection, scope: ProjectScope, image_ids: Collection[int]) -> None:
    scope.touch(conn, image_ids)
    scope.refresh_columns(conn, image_ids)
