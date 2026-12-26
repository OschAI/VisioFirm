"""The values already stored under a project's fields and classes, which a changed document is to fit.

:class:`StoredValues` counts what a change would touch, :func:`map_values` drops what it does not accept.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import JsonValue
from sqlalchemy import Column, ColumnElement, Connection, Select, Update, func, or_, select, update

from visiofirm.core.fields import AttributeDef, dump_values, load_values, reconcile_values
from visiofirm.db.tables import (
    _now,
    annotation,
    annotation_set,
    image,
    item_response,
    project_task,
    set_annotation,
    timeline_item,
    video,
)
from visiofirm.schema.document import ProjectSchemaDocument

Values = dict[str, JsonValue]
# The attributes of an object, by its task's id and its class.
Attributes = dict[tuple[int, str], list[AttributeDef]]

# What people see labelled, and where each keeps its values.
_LABELLED = (
    (annotation, annotation.c.attributes),
    (set_annotation, set_annotation.c.attributes),
    (timeline_item, timeline_item.c["values"]),
)


def _answers_of(project_id: int) -> ColumnElement[bool]:
    images = select(image.c.id).where(image.c.project_id == project_id)
    videos = select(video.c.id).where(video.c.project_id == project_id)
    return or_(item_response.c.image_id.in_(images), item_response.c.video_id.in_(videos))


# ------------------------------------------------------------- what is stored
class StoredValues:
    """What a project has stored under its tasks, classes and fields."""

    def __init__(self, conn: Connection, project_id: int) -> None:
        self._conn = conn
        self._project_id = project_id

    def task_ids(self) -> dict[str, int]:
        """Of every task by its key, archived ones too."""
        tasks = self._conn.execute(select(project_task).where(project_task.c.project_id == self._project_id))
        return {row.key: row.id for row in tasks}

    def answers(self) -> list[Values]:
        """What was answered to the fields, in the final annotations and in people's sets."""
        given = select(item_response.c["values"]).where(_answers_of(self._project_id))
        return [load_values(raw) for raw in self._conn.execute(given).scalars()]

    def labelled(self, task_id: int, label: str | None = None) -> int:
        """How many objects, events and segments a task has, or one class of it."""
        total = 0
        for table, _values in _LABELLED:
            counted = select(func.count()).select_from(table).where(table.c.task_id == task_id)
            if label is not None:
                counted = counted.where(table.c.label == label)
            total += self._conn.execute(counted).scalar_one()
        return total

    def of_class(self, task_id: int, label: str) -> list[Values]:
        """The attributes of everything of one class."""
        found: list[Values] = []
        for table, values in _LABELLED:
            stored = select(values).where(table.c.task_id == task_id, table.c.label == label)
            found += [load_values(raw) for raw in self._conn.execute(stored).scalars()]
        return found


# ------------------------------------------------- fitted to a changed document
def map_values(conn: Connection, project_id: int, doc: ProjectSchemaDocument, version: int) -> None:
    """Drop what the fields and classes of ``doc`` do not accept from answers, objects and timelines."""
    _map_answers(conn, project_id, doc.fields, version)
    attributes = _attributes(conn, project_id, doc)
    drawn = select(annotation.c.id, annotation.c.task_id, annotation.c.label, annotation.c.attributes)
    _map_objects(
        conn,
        update(annotation),
        annotation.c.id,
        drawn.join(image, image.c.id == annotation.c.image_id).where(
            image.c.project_id == project_id, annotation.c.attributes.is_not(None)
        ),
        attributes,
    )
    in_sets = select(
        set_annotation.c.id, set_annotation.c.task_id, set_annotation.c.label, set_annotation.c.attributes
    )
    _map_objects(
        conn,
        update(set_annotation),
        set_annotation.c.id,
        in_sets.join(annotation_set, annotation_set.c.id == set_annotation.c.set_id)
        .join(image, image.c.id == annotation_set.c.image_id)
        .where(image.c.project_id == project_id, set_annotation.c.attributes.is_not(None)),
        attributes,
    )
    _map_timelines(conn, project_id, attributes, version)


def _map_answers(conn: Connection, project_id: int, fields: Sequence[AttributeDef], version: int) -> None:
    choices = {defn.key: defn.options for defn in fields if defn.type == "multi"}
    for row in conn.execute(select(item_response).where(_answers_of(project_id))).mappings().all():
        stored = load_values(row["values"])
        for key, options in choices.items():  # those still there stay, though others are gone
            chosen = stored.get(key)
            if isinstance(chosen, list):
                stored[key] = [choice for choice in chosen if choice in options]
        values = dump_values(reconcile_values(fields, stored)) or "{}"
        conn.execute(
            update(item_response)
            .where(item_response.c.id == row["id"])
            .values(values=values, schema_version=version, updated_at=_now())
        )


def _attributes(conn: Connection, project_id: int, doc: ProjectSchemaDocument) -> Attributes:
    live = select(project_task).where(
        project_task.c.project_id == project_id, project_task.c.archived_at.is_(None)
    )
    ids = {row.key: row.id for row in conn.execute(live)}
    return {
        (ids[task.key], cls.name): [defn for defn in cls.attributes if defn.scope != "track"]
        for task in doc.tasks
        for cls in task.classes
    }


def _map_objects(
    conn: Connection,
    change: Update,
    changed: Column[int],
    stored: Select[int, int, str, str | None],
    attributes: Attributes,
) -> None:
    for row_id, task_id, label, raw in conn.execute(stored).all():
        accepted = attributes.get((task_id, label))
        if accepted is None:
            continue
        before = load_values(raw)
        after = reconcile_values(accepted, before)
        if after != before:
            conn.execute(change.where(changed == row_id).values(attributes=dump_values(after)))


def _map_timelines(conn: Connection, project_id: int, attributes: Attributes, version: int) -> None:
    stored = (
        select(timeline_item)
        .join(video, video.c.id == timeline_item.c.video_id)
        .where(video.c.project_id == project_id)
    )
    for row in conn.execute(stored).mappings().all():
        accepted = attributes.get((row["task_id"], row["label"]))
        if accepted is None:
            continue
        values = dump_values(reconcile_values(accepted, load_values(row["values"]))) or "{}"
        conn.execute(
            update(timeline_item)
            .where(timeline_item.c.id == row["id"])
            .values(values=values, schema_version=version, updated_at=_now())
        )
