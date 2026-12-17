"""Uncertainty ordering (active-learning lite): which image to label next.

The three orders the queue and API share are defined in ``db.uncertainty``:
least confident (lowest top prediction confidence), smallest margin (top
confidence minus the next distinct one) and images with no prediction above a
threshold. The same ordering feeds ``POST /queue/next`` and the listing API.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image
from visiofirm.db.uncertainty import (
    ORDERS,
    confidence_subqueries,
    order_expressions,
    validate_order,
)
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import UncertainImageOut, UncertaintyOut
from visiofirm.services import runs

__all__ = ["ORDERS", "list_uncertain", "validate_order"]


def _task_id(repo: ProjectRepository, task: str | None) -> int | None:
    if task is None:
        return None
    keys = {t.key: t for t in repo.tasks()}
    if task not in keys:
        raise ValidationFailed("Not a task of this project", task=task, tasks=sorted(keys))
    return keys[task].task_id


def list_uncertain(
    repo: ProjectRepository,
    *,
    order: str = "least_confident",
    threshold: float = 0.5,
    run_id: str | None = None,
    task: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> UncertaintyOut:
    validate_order(order)
    if not 0.0 <= threshold <= 1.0:
        raise ValidationFailed("threshold must be between 0 and 1", threshold=threshold)
    if run_id is not None:
        runs.require_run(repo, run_id)
    task_id = _task_id(repo, task)
    top1, top2, count = confidence_subqueries(task_id, run_id)
    extra, order_by = order_expressions(order, threshold, task_id=task_id, run_id=run_id)
    statement = (
        select(
            image.c.id,
            image.c.path,
            count.label("predictions"),
            top1.label("max_confidence"),
            top2.label("second_confidence"),
        )
        .where(image.c.project_id == repo.project_id, *extra)
        .order_by(*order_by)
        .offset(max(0, int(offset)))
        .limit(max(1, min(int(limit), 500)))
    )
    with connection() as conn:
        rows = conn.execute(statement).mappings().all()
    items: list[UncertainImageOut] = []
    for row in rows:
        top = row["max_confidence"]
        second = row["second_confidence"]
        margin = None
        if top is not None:
            margin = round(float(top) - float(second), 6) if second is not None else float(top)
        items.append(
            UncertainImageOut(
                image_id=row["id"],
                filename=Path(row["path"]).name,
                predictions=int(row["predictions"] or 0),
                max_confidence=float(top) if top is not None else None,
                margin=margin,
                above_threshold=top is not None and float(top) > threshold,
            )
        )
    return UncertaintyOut(order=order, threshold=threshold, run_id=run_id, items=items)
