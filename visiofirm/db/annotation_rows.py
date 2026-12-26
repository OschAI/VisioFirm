"""How an annotation is stored: its columns, what makes two of them the same, and the task each goes under."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import replace

from sqlalchemy import Connection

from visiofirm.db.scope import ProjectScope
from visiofirm.db.tasks import Tasks
from visiofirm.domain import Annotation
from visiofirm.errors import NotFound, ValidationFailed

Stored = float | str | int | None


def geometry_columns(item: Annotation) -> dict[str, Stored]:
    """The geometry columns for one annotation, and the task it is filed under.

    A box, polygon or mask, 3D box, or none; another registry type's geometry JSON.
    """
    box = item.box
    segmentation = list(item.polygon.points) if item.polygon else item.mask.as_values() if item.mask else None
    return {
        "x": box.x if box else None,
        "y": box.y if box else None,
        "width": box.width if box else None,
        "height": box.height if box else None,
        "rotation": item.rotation,
        "segmentation": json.dumps(segmentation) if segmentation is not None else None,
        "box3d": json.dumps(item.box3d.as_values()) if item.box3d else None,
        "geometry": item.geometry,
        "attributes": item.attributes,
        "text": item.text,
        "reading_order": item.reading_order,
        "text_meta": item.text_meta,
        "task_id": item.task_id,
        "track_id": item.track_id,
        "run_id": item.run_id,
    }


def stored_as_written(item: Annotation, run_id: str | None) -> dict[str, Stored]:
    """What an annotation says of itself, and the run that wrote it."""
    if item.confidence is not None and not 0.0 <= item.confidence <= 1.0:
        raise ValidationFailed(f"The score of '{item.label}' is not a number from 0 to 1", label=item.label)
    said = {"kind": str(item.kind), "label": item.label, "confidence": item.confidence}
    return {**said, **geometry_columns(item), "run_id": run_id}


def content_of(item: Annotation) -> Annotation:
    """Strip row identity so two annotations compare by content alone."""
    return replace(item, annotation_id=None, image_id=None, user_id=None, origin=None, run_id=None)


def filed(conn: Connection, scope: ProjectScope, items: Iterable[Annotation]) -> list[Annotation]:
    """Each annotation with the task it goes under, which stays until the caller's transaction ends.

    Bound, every one goes under the bound task. Unbound, one that names
    no task goes under the first -- a preset's only one -- and one that
    names an archived task is refused: writes replace only the active
    tasks' rows. So is any whose task was deleted meanwhile.
    """
    items = list(items)
    if not items:
        return []
    tasks = Tasks(scope).hold(conn)
    active = [task.task_id for task in tasks if not task.archived]
    if scope.bound_task is not None:
        home = scope.bound_task.task_id
        items = [replace(a, task_id=home) for a in items]
    else:
        home = active[0] if active else Tasks(scope).current().task_id  # no task: current() refuses
        items = [a if a.task_id is not None else replace(a, task_id=home) for a in items]
    named = {a.task_id for a in items}
    if named - {task.task_id for task in tasks}:
        raise NotFound("Task not found", tasks=[task.key for task in tasks if not task.archived])
    if scope.bound_task is None and named.difference(active):
        raise ValidationFailed("That task is archived: bring it back first")
    return items
