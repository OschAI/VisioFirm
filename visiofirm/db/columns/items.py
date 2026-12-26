"""What the values of custom columns are worked out from, read for several images or videos at once."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from pydantic import JsonValue
from sqlalchemy import Connection, null, select
from sqlalchemy.engine import RowMapping

from visiofirm.annotypes import get_type
from visiofirm.core.fields import AttributeDef, load_values
from visiofirm.db.columns.definitions import hold_columns
from visiofirm.db.engine import among
from visiofirm.db.project_schema import stored_document_fields
from visiofirm.db.tables import (
    annotation,
    annotation_set,
    frame,
    image,
    item_response,
    project_task,
    set_annotation,
    timeline_item,
    video,
)
from visiofirm.domain import Annotation
from visiofirm.schema.document import AgreementColumnSource, FieldColumnSource, MetaColumnSource
from visiofirm.schemas.labels import ProjectColumnOut

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope

ItemKind = Literal["image", "video"]


@dataclass(frozen=True, slots=True)
class Task:
    task_id: int
    # Its objects are events and segments of a video, not drawn on images.
    timeline: bool
    archived: bool


@dataclass(frozen=True, slots=True)
class LabelledObject:
    """A person's annotation, or an event or segment of a video."""

    task_id: int
    label: str
    values: dict[str, JsonValue]
    text: str | None = None


@dataclass(frozen=True, slots=True)
class Prediction:
    task_id: int
    confidence: float
    run_id: str | None


@dataclass(slots=True)
class Item:
    """One image or video."""

    meta: dict[str, JsonValue] = field(default_factory=dict)
    objects: list[LabelledObject] = field(default_factory=list)
    timeline: list[LabelledObject] = field(default_factory=list)
    predictions: list[Prediction] = field(default_factory=list)
    # The answers to the item fields, by annotation set: 0 is the team's.
    responses: dict[int, dict[str, JsonValue]] = field(default_factory=dict)
    # The sets of the people who annotated an image on their own and submitted it.
    submitted: list[int] = field(default_factory=list)
    # What they drew, by set, and the final annotations: read only where agreement on a task is asked.
    drawn_by_set: dict[int, list[Annotation]] = field(default_factory=dict)
    final: list[Annotation] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ItemBatch:
    kind: ItemKind
    fields: dict[str, AttributeDef]
    tasks: dict[str, Task]
    columns: list[ProjectColumnOut]
    items: dict[int, Item]

    def active_task(self, key: str | None) -> Task | None:
        task = self.tasks.get(key) if key else None
        return None if task is None or task.archived else task


def read_items(conn: Connection, scope: ProjectScope, kind: ItemKind, ids: Sequence[int]) -> ItemBatch:
    """Everything the columns of these items are worked out from, in a fixed number of queries.

    An item or a column deleted meanwhile is not among them.
    """
    fields, _weights = stored_document_fields(conn, scope.project_id)
    tasks = _tasks(conn, scope)
    columns = hold_columns(conn, scope)
    items = _there(conn, scope, kind, ids)
    # Fields and metadata are on the item itself: a project with only those never reads its objects.
    drawn = any(not isinstance(column.source, (FieldColumnSource, MetaColumnSource)) for column in columns)
    if drawn and kind == "image":
        _read_images(conn, items)
        if any(isinstance(column.source, AgreementColumnSource) and column.source.task for column in columns):
            _read_passes(conn, items)
    elif drawn:
        _read_videos(conn, scope, items)
    answered = item_response.c.image_id if kind == "image" else item_response.c.video_id
    for row in conn.execute(select(item_response).where(among(answered, items))).mappings():
        items[row[answered]].responses[row["set_id"]] = load_values(row["values"])
    return ItemBatch(kind, {defn.key: defn for defn in fields}, tasks, columns, items)


def _tasks(conn: Connection, scope: ProjectScope) -> dict[str, Task]:
    rows = conn.execute(
        select(project_task)
        .where(project_task.c.project_id == scope.project_id)
        .order_by(project_task.c.position)
    ).mappings()
    return {
        row["key"]: Task(
            row["id"], get_type(row["type_key"]).scope == "timeline", row["archived_at"] is not None
        )
        for row in rows
    }


def _there(conn: Connection, scope: ProjectScope, kind: ItemKind, ids: Sequence[int]) -> dict[int, Item]:
    table = image if kind == "image" else video
    owned = select(table.c.id, table.c.meta).where(table.c.project_id == scope.project_id)
    return {row.id: Item(load_values(row.meta)) for row in conn.execute(owned.where(among(table.c.id, ids)))}


def _read_images(conn: Connection, items: dict[int, Item]) -> None:
    """The items are the project's own: to ask it again of each object can take PostgreSQL minutes after an import."""
    _add_objects(
        items,
        conn.execute(
            select(annotation.c.image_id.label("item_id"), *_OF_OBJECTS)
            .where(among(annotation.c.image_id, items))
            .order_by(annotation.c.id)
        ).mappings(),
    )
    for set_id, image_id, status in conn.execute(
        select(annotation_set.c.id, annotation_set.c.image_id, annotation_set.c.status)
        .where(among(annotation_set.c.image_id, items))
        .order_by(annotation_set.c.id)
    ):
        items[image_id].drawn_by_set[set_id] = []
        if status == "submitted":
            items[image_id].submitted.append(set_id)


def _read_passes(conn: Connection, items: dict[int, Item]) -> None:
    """The objects with their geometry, of the images that people annotated on their own."""
    several = [image_id for image_id, item in items.items() if item.drawn_by_set]
    if not several:
        return
    for row in conn.execute(
        select(annotation)
        .where(among(annotation.c.image_id, several), annotation.c.confidence.is_(None))
        .order_by(annotation.c.id)
    ):
        items[row.image_id].final.append(Annotation.from_row(row._asdict()))
    for row in conn.execute(
        select(
            set_annotation,
            annotation_set.c.image_id,
            annotation_set.c.owner_id.label("user_id"),
            null().label("confidence"),
        )
        .join(annotation_set, annotation_set.c.id == set_annotation.c.set_id)
        .where(among(annotation_set.c.image_id, several))
        .order_by(set_annotation.c.id)
    ):
        items[row.image_id].drawn_by_set[row.set_id].append(Annotation.from_row(row._asdict()))


def _read_videos(conn: Connection, scope: ProjectScope, items: dict[int, Item]) -> None:
    chosen = (video.c.project_id == scope.project_id, among(video.c.id, items))
    _add_objects(
        items,
        conn.execute(
            select(frame.c.video_id.label("item_id"), *_OF_OBJECTS)
            .select_from(annotation)
            .join(frame, frame.c.image_id == annotation.c.image_id)
            .join(video, video.c.id == frame.c.video_id)
            .where(*chosen)
            .order_by(annotation.c.id)
        ).mappings(),
    )
    for row in conn.execute(
        select(timeline_item)
        .join(video, video.c.id == timeline_item.c.video_id)
        .where(*chosen)
        .order_by(timeline_item.c.frame, timeline_item.c.id)
    ).mappings():
        items[row["video_id"]].timeline.append(
            LabelledObject(row["task_id"], row["label"], load_values(row["values"]))
        )


# What most columns read of an object. Its geometry, a label map's pixels say, is slow to read.
_OF_OBJECTS = (
    annotation.c.task_id,
    annotation.c.label,
    annotation.c.confidence,
    annotation.c.attributes,
    annotation.c.text,
    annotation.c.run_id,
)


def _add_objects(items: dict[int, Item], rows: Iterable[RowMapping]) -> None:
    for row in rows:
        item = items[row["item_id"]]
        if row["confidence"] is None:
            values = load_values(row["attributes"])
            item.objects.append(LabelledObject(row["task_id"], row["label"], values, row["text"]))
        else:
            item.predictions.append(Prediction(row["task_id"], float(row["confidence"]), row["run_id"]))
