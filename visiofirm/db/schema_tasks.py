"""Making a project's tasks and classes those of a document."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import Connection, Select, delete, insert, select, update
from sqlalchemy.engine import Row, RowMapping

from visiofirm.annotypes import get_type
from visiofirm.core.fields import dump_attribute_schema, parse_field_schema
from visiofirm.core.skeletons import dump_skeleton
from visiofirm.db.classes import Classes
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, project_class, project_task
from visiofirm.db.tasks import Tasks
from visiofirm.domain import Media
from visiofirm.schema.document import ClassDoc, ProjectSchemaDocument, TaskDoc

# What becomes of a task or class that the document leaves out: hidden with its work, or gone with it.
Strategy = Literal["archive", "map"]


def sync_tasks(
    conn: Connection, scope: ProjectScope, doc: ProjectSchemaDocument, strategy: Strategy, media: Media
) -> None:
    live = (
        select(project_task)
        .where(project_task.c.project_id == scope.project_id, project_task.c.archived_at.is_(None))
        .order_by(project_task.c.position, project_task.c.id)
    )
    before = {row["key"]: row for row in conn.execute(live).mappings()}
    wanted = {task.key for task in doc.tasks}
    for key, row in before.items():
        if key not in wanted:
            _put_away(conn, scope.project_id, key, row["id"], strategy)
    for position, task in enumerate(doc.tasks):
        task_id = _store_task(conn, scope.project_id, task, position, before.get(task.key), strategy)
        _sync_classes(conn, scope, task_id, task, strategy, media)


def _put_away(conn: Connection, project_id: int, key: str, task_id: int, strategy: Strategy) -> None:
    if strategy == "map":
        conn.execute(delete(project_task).where(project_task.c.id == task_id))
        return
    free = _archived_key(conn, project_id, key, task_id)
    conn.execute(
        update(project_task).where(project_task.c.id == task_id).values(key=free, archived_at=_now())
    )


def _archived_key(conn: Connection, project_id: int, key: str, task_id: int) -> str:
    """A key that no task has, which leaves its own to another."""
    candidate = f"{key[:45]}-archived-{task_id}"
    while conn.execute(_with_key(project_id, candidate)).first():
        candidate = f"{candidate[:60]}x"
    return candidate


def _with_key(project_id: int, key: str) -> Select[int]:
    return select(project_task.c.id).where(project_task.c.project_id == project_id, project_task.c.key == key)


def _store_task(
    conn: Connection,
    project_id: int,
    task: TaskDoc,
    position: int,
    before: RowMapping | None,
    strategy: Strategy,
) -> int:
    """The id of the task: the one it had, unless it is new or of another type now."""
    kind = get_type(task.type)
    values = {
        "name": task.name or kind.label,
        "type_version": kind.version,
        "config": kind.config.model_validate(task.config).model_dump_json(),
        "position": position,
    }
    if before is not None and before["type_key"] == task.type:
        conn.execute(update(project_task).where(project_task.c.id == before["id"]).values(values))
        return int(before["id"])
    if before is not None:
        _put_away(conn, project_id, task.key, before["id"], strategy)
    hidden = conn.execute(_with_key(project_id, task.key).order_by(project_task.c.id)).scalar()
    if hidden is not None:  # one archived long ago
        _put_away(conn, project_id, task.key, hidden, "archive")
    owned = {"project_id": project_id, "key": task.key, "type_key": task.type}
    made = conn.execute(insert(project_task).values(owned | values))
    key: Row[int] | None = made.inserted_primary_key
    assert key is not None
    return key[0]


def _sync_classes(
    conn: Connection, scope: ProjectScope, task_id: int, task: TaskDoc, strategy: Strategy, media: Media
) -> None:
    stored = select(project_class).where(project_class.c.task_id == task_id)
    ids = {row.name: row.id for row in conn.execute(stored)}
    wanted = {cls.name for cls in task.classes}
    for name, class_id in ids.items():
        if name not in wanted:
            if strategy == "map":
                Classes(scope.for_task(Tasks(scope).named(task.key))).delete_objects(name)
            conn.execute(delete(project_class).where(project_class.c.id == class_id))
    for position, cls in enumerate(task.classes):
        values = _class_values(cls, position, media)
        if cls.name in ids:
            conn.execute(update(project_class).where(project_class.c.id == ids[cls.name]).values(values))
        else:
            owned = {"project_id": scope.project_id, "task_id": task_id, "name": cls.name}
            conn.execute(insert(project_class).values(owned | values))


def _class_values(cls: ClassDoc, position: int, media: Media) -> dict[str, str | int | None]:
    attributes = [defn.model_dump(mode="json", exclude_none=True) for defn in cls.attributes]
    return {
        "attributes": dump_attribute_schema(parse_field_schema(attributes, media=media)),
        "skeleton": dump_skeleton(cls.skeleton),
        "hotkey": cls.hotkey,
        "position": position,
    }
