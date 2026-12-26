"""Every condition an :class:`~visiofirm.db.records.ImageFilter` puts on a project's images."""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Connection, func, not_, select
from sqlalchemy.sql import ColumnElement

from visiofirm.db.engine import get_engine
from visiofirm.db.field_conditions import attribute_conditions
from visiofirm.db.filters.attributes import by_key, class_attributes
from visiofirm.db.filters.comparisons import Contains
from visiofirm.db.filters.images import FileName, HasOpenFlag, status_condition
from visiofirm.db.filters.objects import HasText, has_object, origin_like
from visiofirm.db.records import ImageFilter
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, image
from visiofirm.db.workflow import queue_condition


def conditions(conn: Connection, scope: ProjectScope, f: ImageFilter) -> list[ColumnElement[bool]]:
    """What an image has to fulfil to be listed; that it is the project's comes first."""
    where = [image.c.project_id == scope.project_id, *_on_objects(scope, f), *_on_the_image(scope, f)]
    if f.attrs:
        definitions = by_key(class_attributes(conn, scope).values())
        dialect = get_engine().dialect.name
        where.append(
            has_object(scope, *attribute_conditions(annotation.c.attributes, f.attrs, definitions, dialect))
        )
    asked = [*f.columns, *([f.rules] if f.rules is not None else [])]
    where += [found for rule in asked if (found := rule.condition(scope)) is not None]
    return where


def _on_objects(scope: ProjectScope, f: ImageFilter) -> Iterator[ColumnElement[bool]]:
    human = annotation.c.confidence.is_(None)
    machine = annotation.c.confidence.is_not(None)
    if f.annotated is not None:
        yield _either(has_object(scope, human), f.annotated)
    if f.predicted is not None:
        yield _either(has_object(scope, machine), f.predicted)
    if f.has_class is not None:
        yield has_object(scope, annotation.c.label == f.has_class)
    bounds = []
    if f.min_confidence is not None:
        bounds.append(annotation.c.confidence >= f.min_confidence)
    if f.max_confidence is not None:
        bounds.append(annotation.c.confidence <= f.max_confidence)
    if bounds:
        yield has_object(scope, machine, *bounds)
    # Boxes of every task, as the grid has always counted them.
    boxes = select(func.count(annotation.c.id)).where(annotation.c.image_id == image.c.id).scalar_subquery()
    if f.min_boxes is not None:
        yield boxes >= f.min_boxes
    if f.max_boxes is not None:
        yield boxes <= f.max_boxes
    if f.origin is not None:
        yield has_object(scope, origin_like(f.origin))
    if f.text:
        yield HasText(Contains(f.text)).condition(scope)


def _on_the_image(scope: ProjectScope, f: ImageFilter) -> Iterator[ColumnElement[bool]]:
    if f.reviewed is not None:
        yield image.c.reviewed_at.is_not(None) if f.reviewed else image.c.reviewed_at.is_(None)
    if f.flagged is not None:
        yield _either(HasOpenFlag().condition(scope), f.flagged)
    if f.status is not None:
        yield status_condition(f.status)
    if f.stage is not None:
        yield image.c.stage == f.stage
    if f.queue is not None:
        yield queue_condition(f.queue)
    if f.search:
        yield FileName(Contains(f.search)).condition(scope)
    if f.split is not None:
        yield image.c.split == f.split


def _either(found: ColumnElement[bool], wanted: bool) -> ColumnElement[bool]:
    return found if wanted else not_(found)
