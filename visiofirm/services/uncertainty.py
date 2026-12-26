"""Uncertainty ordering (active-learning lite): which image to label next.

The three orders the queue and API share are defined in ``db.uncertainty``:
least confident (lowest top prediction confidence), smallest margin (top
confidence minus the next distinct one) and images with no prediction above a
threshold. The same ordering feeds ``POST /queue/next`` and the listing API.
"""

from __future__ import annotations

from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.db.uncertainty import ORDERS, validate_order
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.runs import UncertaintyOut

__all__ = ["ORDERS", "list_uncertain", "validate_order"]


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
    known_order = validate_order(order)
    if not 0.0 <= threshold <= 1.0:
        raise ValidationFailed("threshold must be between 0 and 1", threshold=threshold)
    if run_id is not None:
        get_run(repo.project_scope, run_id)
    items = repo.uncertain.images(
        known_order,
        threshold,
        task_id=None if task is None else _task_id(repo, task),
        run_id=run_id,
        limit=max(1, min(limit, 500)),
        offset=max(0, offset),
    )
    return UncertaintyOut(order=known_order, threshold=threshold, run_id=run_id, items=items)


def _task_id(repo: ProjectRepository, task: str) -> int:
    ids = {live.key: live.task_id for live in repo.tasks.all()}
    if task not in ids:
        raise ValidationFailed("Not a task of this project", task=task, tasks=sorted(ids))
    return ids[task]
