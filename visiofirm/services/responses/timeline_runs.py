"""Which run each event and segment of a save is of: a model's stay of the one that found them."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace

from visiofirm.core.actor import current as current_actor
from visiofirm.db import Connection
from visiofirm.db.answers import TimelineItem
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import NewRun, add_run, require_runs
from visiofirm.services.runs import first_task_id, infer_kind, infer_model, library_version


def with_runs(
    conn: Connection,
    repo: ProjectRepository,
    timeline: Sequence[TimelineItem],
    *,
    before: Sequence[TimelineItem],
    of_all: str | None,
    origin: str,
) -> tuple[list[TimelineItem], str | None]:
    """The items with their runs, and the run that was made for the predictions that had none.

    ``of_all`` is the run that the save names for the whole answer, ``before`` is what it replaces.
    """
    require_runs(
        conn, repo.project_scope, {item.run_id for item in timeline} - {item.run_id for item in before}
    )
    if of_all is not None:
        return [replace(item, run_id=item.run_id or of_all) for item in timeline], None
    known = _with_known_runs(timeline, before)
    new = [item for item in known if item.run_id is None and item.confidence is not None]
    if not new:
        return known, None
    made = _new_run(conn, repo, origin, {item.task for item in new})
    found = [
        replace(item, run_id=made) if item.run_id is None and item.confidence is not None else item
        for item in known
    ]
    return found, made


def _with_known_runs(timeline: Sequence[TimelineItem], before: Sequence[TimelineItem]) -> list[TimelineItem]:
    """An item that names no run and is stored already has the run it is stored with."""
    stored: defaultdict[tuple[object, ...], list[TimelineItem]] = defaultdict(list)
    for item in before:
        stored[_what(item)].append(item)
    found = []
    for item in timeline:
        same = stored[_what(item)]
        there = next((one for one in same if item.origin in (None, one.origin)), None)
        if there is not None:
            same.remove(there)
        found.append(replace(item, run_id=there.run_id) if there and item.run_id is None else item)
    return found


def _what(item: TimelineItem) -> tuple[object, ...]:
    return item.kind, item.task, item.label, item.frame, item.confidence


def _new_run(conn: Connection, repo: ProjectRepository, origin: str, tasks: set[str]) -> str:
    """A run of the task its predictions are of; of the project's first where they are of several."""
    who = current_actor()
    if origin == "human":
        origin = "model:manual"
    model = infer_model(origin, who)
    of_task = [task for task in repo.tasks.all() if {task.key} == tasks]
    run = NewRun(
        kind=infer_kind(origin, who),
        model=model,
        version=library_version(model),
        parameters={"source": "timeline"},
        origin=origin,
        task_id=of_task[0].task_id if of_task else first_task_id(repo),
        user_id=who.user_id,
    )
    return add_run(conn, repo.project_scope, run)
