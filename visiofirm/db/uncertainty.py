"""SQL for uncertainty ordering: how confident a project's predictions are per image.

These expressions are correlated scalar subqueries over ``annotation``, so a
queue next or a sorted listing of 100k images stays one indexed query on
SQLite and PostgreSQL alike. They are shared by the queue (``db.workflow``)
and the uncertainty listing (:class:`Uncertain`).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import and_, func, or_, select
from sqlalchemy.sql import ColumnElement

from visiofirm.db.engine import connection
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, image
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.runs import UncertainImageOut, UncertaintyOrder

ORDERS: tuple[UncertaintyOrder, ...] = ("least_confident", "margin", "no_predictions_above")


def validate_order(order: str) -> UncertaintyOrder:
    for known in ORDERS:
        if order == known:
            return known
    raise ValidationFailed("Unknown uncertainty order", order=order, options=list(ORDERS))


def _condition(task_id: int | None, run_id: str | None) -> ColumnElement[bool]:
    conditions: list[ColumnElement[bool]] = [
        annotation.c.image_id == image.c.id,
        annotation.c.confidence.is_not(None),
    ]
    if task_id is not None:
        conditions.append(annotation.c.task_id == task_id)
    if run_id is not None:
        conditions.append(annotation.c.run_id == run_id)
    return and_(*conditions)


def confidence_subqueries(
    task_id: int | None = None, run_id: str | None = None
) -> tuple[ColumnElement[float | None], ColumnElement[float | None], ColumnElement[int]]:
    """Highest and second-highest distinct prediction confidence, and prediction count."""
    where = _condition(task_id, run_id)
    top1 = select(func.max(annotation.c.confidence)).where(where).correlate(image).scalar_subquery()
    top2 = (
        select(func.max(annotation.c.confidence))
        .where(and_(where, annotation.c.confidence < top1))
        .correlate(image)
        .scalar_subquery()
    )
    count = select(func.count(annotation.c.id)).where(where).correlate(image).scalar_subquery()
    return top1, top2, count


def order_expressions(
    order: str,
    threshold: float,
    *,
    task_id: int | None = None,
    run_id: str | None = None,
) -> tuple[list[ColumnElement[bool]], Sequence[ColumnElement[object]]]:
    """Extra WHERE conditions and the ORDER BY for ``order``.

    least_confident: the highest prediction confidence ascending, images with
    none first. margin: highest minus second-highest distinct confidence
    ascending (the highest alone when only one confidence exists; 0 with none).
    no_predictions_above: only images whose highest confidence is at most
    ``threshold`` (none included), ordered by it ascending.
    """
    validate_order(order)
    top1, top2, _count = confidence_subqueries(task_id, run_id)
    if order == "least_confident":
        return [], [top1.asc().nullsfirst(), image.c.id]
    if order == "margin":
        margin = func.coalesce(top1, 0.0) - func.coalesce(top2, 0.0)
        return [], [margin.asc(), image.c.id]
    return [or_(top1.is_(None), top1 <= threshold)], [top1.asc().nullsfirst(), image.c.id]


class Uncertain:
    """The images of a project, the least certain first."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def images(
        self,
        order: UncertaintyOrder,
        threshold: float,
        *,
        task_id: int | None,
        run_id: str | None,
        limit: int,
        offset: int,
    ) -> list[UncertainImageOut]:
        top, second, count = confidence_subqueries(task_id, run_id)
        extra, order_by = order_expressions(order, threshold, task_id=task_id, run_id=run_id)
        columns = select(image.c.id, image.c.path, count, top.label("top"), second.label("second"))
        chosen = columns.where(image.c.project_id == self._scope.project_id, *extra)
        with connection() as conn:
            rows = conn.execute(chosen.order_by(*order_by).offset(offset).limit(limit))
            return [
                UncertainImageOut(
                    image_id=image_id,
                    filename=Path(path).name,
                    predictions=number,
                    max_confidence=first,
                    margin=first if first is None or next_one is None else round(first - next_one, 6),
                    above_threshold=first is not None and first > threshold,
                )
                for image_id, path, number, first, next_one in rows
            ]
