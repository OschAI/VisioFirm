"""SQL for uncertainty ordering: how confident a project's predictions are per image.

These expressions are correlated scalar subqueries over ``annotation``, so a
queue next or a sorted listing of 100k images stays one indexed query on
SQLite and PostgreSQL alike. They are shared by the queue (``db.workflow``)
and the uncertainty listing (``services.uncertainty``).
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import and_, func, or_, select
from sqlalchemy.sql import ColumnElement

from visiofirm.db.tables import annotation, image
from visiofirm.errors import ValidationFailed

ORDERS = ("least_confident", "margin", "no_predictions_above")


def validate_order(order: str) -> str:
    if order not in ORDERS:
        raise ValidationFailed("Unknown uncertainty order", order=order, options=list(ORDERS))
    return order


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
