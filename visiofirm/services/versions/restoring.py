"""What an undo or a merge brings back into the project: its images held, its classes and tracks there again."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence

from visiofirm.core.fields import (
    dump_values,
    load_values,
    readable_values,
)
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import Conflict
from visiofirm.services.versions.contents import image_key
from visiofirm.services.versions.tasks import VersionTasks
from visiofirm.services.versions.tracks_back import Row, TracksBack, rows_with_tracks


def hold(repo: ProjectRepository, image_ids: Collection[int]) -> set[int]:
    """Keep others from saving these images until the transaction ends; those that exist.

    What is brought back to them may add classes: the project is held first, as in every change of a class.
    """
    with connection() as conn:
        repo.project_scope.lock(conn)
        return set(repo.project_scope.hold_images(conn, image_ids))


def hold_named(repo: ProjectRepository, names: Collection[str]) -> dict[str, int]:
    """:func:`hold` those of the project's images that have these names; their ids."""
    found = {key: r.image_id for r in repo.images.all() if (key := image_key(r.path)) in names}
    there = hold(repo, found.values())
    return {key: image_id for key, image_id in found.items() if image_id in there}


def add_missing_classes(
    repo: ProjectRepository, used: Iterable[tuple[int | None, str]], source: VersionTasks | None = None
) -> None:
    """Give the project's tasks the classes that objects brought back to them have, in ``source``'s order.

    ``used`` has the task and the class of each object.
    """
    labels: dict[int | None, set[str]] = {}
    for task_id, label in used:
        labels.setdefault(task_id, set()).add(label)
    if not labels:
        return
    schemas = repo.classes.schemas_by_task()
    for task in repo.tasks.all(archived=True):
        missing = labels.get(task.task_id, set()) - schemas.get(task.task_id, {}).keys()
        if missing:
            theirs = source.classes.get(task.task_id, {}) if source else {}
            in_order = [name for name in theirs if name in missing]
            repo.for_task(task).classes.add_used([*in_order, *sorted(missing - theirs.keys())])


def to_restore(
    repo: ProjectRepository, found: Mapping[int, Sequence[Row]]
) -> tuple[dict[int, list[Row]], TracksBack]:
    """The rows by image that an undo brings back, refused if their task is gone or not known.

    Their classes and tracks return too; also gives what became of the tracks.
    """
    rows = [row for of_image in found.values() for row in of_image]
    gone = {row.get("task_id") for row in rows} - {task.task_id for task in repo.tasks.all(archived=True)}
    if gone:
        raise Conflict("These objects cannot come back: their task was deleted since", objects=len(rows))
    add_missing_classes(repo, ((_task_of(row), str(row["label"])) for row in rows))
    for row in rows:
        if isinstance(values := row.get("attributes"), str):
            row["attributes"] = dump_values(readable_values(load_values(values)))
    return rows_with_tracks(repo, found)


def _task_of(row: Row) -> int | None:
    return task_id if isinstance(task_id := row.get("task_id"), int) else None
