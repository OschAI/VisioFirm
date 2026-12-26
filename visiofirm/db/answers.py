"""What is said of an item besides its objects: its answers to the fields, and a video's events and segments."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import Column, Connection, delete, insert, select, update
from sqlalchemy.engine import RowMapping

from visiofirm.core.fields import dump_values, load_values
from visiofirm.db.columns.items import ItemKind
from visiofirm.db.engine import among, connection
from visiofirm.db.runs import RunCounts
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, item_response, project_task, timeline_item

TimelineKind = Literal["event", "segment"]


@dataclass(frozen=True, slots=True)
class Answer:
    """An item's answers to the fields, in the final annotation or in a person's set."""

    values: Mapping[str, JsonValue]
    schema_version: int
    origin: str | None = None
    confidence: float | None = None
    run_id: str | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class TimelineItem:
    """An event or segment of a video, of the task with the key ``task``."""

    task: str
    kind: TimelineKind
    label: str
    frame: int
    end_frame: int | None
    values: Mapping[str, JsonValue]
    origin: str | None = None
    confidence: float | None = None
    run_id: str | None = None
    schema_version: int = 1
    item_id: int = 0  # once it is stored


class Answers:
    """The answers of a project's items. Set 0 has the final ones."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope
        self._active = (
            project_task.c.project_id == scope.project_id,
            project_task.c.archived_at.is_(None),
        )

    def get(self, kind: ItemKind, item_id: int, set_id: int = 0) -> Answer | None:
        mine = (_of(kind) == item_id, item_response.c.set_id == set_id)
        with connection() as conn:
            row = conn.execute(select(item_response).where(*mine)).mappings().first()
        return None if row is None else _answer(row)

    def of_images(self, image_ids: Collection[int]) -> dict[int, Answer]:
        """The final answers of those of these images that have some."""
        final = (among(item_response.c.image_id, image_ids), item_response.c.set_id == 0)
        with connection() as conn:
            rows = conn.execute(select(item_response).where(*final)).mappings()
            return {row["image_id"]: _answer(row) for row in rows}

    def by_set(self, conn: Connection, image_id: int) -> dict[int, dict[str, JsonValue]]:
        """What was answered on an image in each set; 0 has the final answers."""
        given = select(item_response.c.set_id, item_response.c["values"]).where(
            item_response.c.image_id == image_id
        )
        return {set_id: load_values(values) for set_id, values in conn.execute(given)}

    def final_values(
        self, conn: Connection, kind: ItemKind, item_ids: Collection[int]
    ) -> dict[int, dict[str, JsonValue]]:
        """The final answers of those of these items that have some."""
        final = (among(_of(kind), item_ids), item_response.c.set_id == 0)
        answered = conn.execute(select(_of(kind), item_response.c["values"]).where(*final))
        return {item_id: load_values(values) for item_id, values in answered}

    def put(
        self,
        conn: Connection,
        kind: ItemKind,
        item_id: int,
        answer: Answer,
        *,
        etag: str,
        replacing: bool,
        set_id: int = 0,
    ) -> None:
        """Store an item's answers, ``replacing`` those it has or as its first. The caller holds the item."""
        said = {
            "values": dump_values(answer.values) or "{}",
            "schema_version": answer.schema_version,
            "origin": answer.origin,
            "confidence": answer.confidence,
            "run_id": answer.run_id,
            "etag": etag,
        }
        mine = (_of(kind) == item_id, item_response.c.set_id == set_id)
        if replacing:
            conn.execute(update(item_response).where(*mine).values(**said, updated_at=_now()))
        else:
            new = {_of(kind).name: item_id, "set_id": set_id, "created_at": _now()}
            conn.execute(insert(item_response).values(**new, **said))

    def timeline(self, video_id: int) -> list[TimelineItem]:
        """A video's events and segments, without those of tasks put away."""
        shown = (
            select(timeline_item, project_task.c.key.label("task"))
            .join(project_task, project_task.c.id == timeline_item.c.task_id)
            .where(timeline_item.c.video_id == video_id, *self._active)
            .order_by(timeline_item.c.frame, timeline_item.c.id)
        )
        with connection() as conn:
            return [_timeline_item(row) for row in conn.execute(shown).mappings()]

    def replace_timeline(
        self,
        conn: Connection,
        video_id: int,
        items: Sequence[TimelineItem],
        *,
        before: Sequence[TimelineItem],
    ) -> None:
        """Store these events and segments in place of those ``before``, and count them for their runs.

        The caller holds the video.
        """
        keys = conn.execute(select(project_task.c.key, project_task.c.id).where(*self._active))
        task_ids = {key: task_id for key, task_id in keys}
        of_video = timeline_item.c.video_id == video_id
        conn.execute(delete(timeline_item).where(of_video, among(timeline_item.c.task_id, task_ids.values())))
        rows = [
            {**_columns(item), "video_id": video_id, "task_id": task_ids[item.task]}
            for item in items
            if item.task in task_ids
        ]
        if rows:
            conn.execute(insert(timeline_item), rows)
        _counted(before, items).store(conn, self._scope)


def _of(kind: ItemKind) -> Column[int]:
    return item_response.c.image_id if kind == "image" else item_response.c.video_id


def _answer(row: RowMapping) -> Answer:
    return Answer(
        values=load_values(row["values"]),
        schema_version=row["schema_version"],
        origin=row["origin"],
        confidence=row["confidence"],
        run_id=row["run_id"],
        updated_at=row["updated_at"],
    )


def _timeline_item(row: RowMapping) -> TimelineItem:
    return TimelineItem(
        task=row["task"],
        kind=row["kind"],
        label=row["label"],
        frame=row["frame"],
        end_frame=row["end_frame"],
        values=load_values(row["values"]),
        origin=row["origin"],
        confidence=row["confidence"],
        run_id=row["run_id"],
        schema_version=row["schema_version"],
        item_id=row["id"],
    )


def _columns(item: TimelineItem) -> dict[str, object]:
    return {
        "kind": item.kind,
        "label": item.label,
        "frame": item.frame,
        "end_frame": item.end_frame,
        "values": dump_values(item.values) or "{}",
        "schema_version": item.schema_version,
        "origin": item.origin,
        "confidence": item.confidence,
        "run_id": item.run_id,
        "created_at": _now(),
    }


def _counted(before: Sequence[TimelineItem], after: Sequence[TimelineItem]) -> RunCounts:
    """What the predictions among a video's events and segments change in the counts of their runs."""
    counts = RunCounts()
    for items, sign in ((before, -1), (after, 1)):
        predicted = [(i.run_id, i.label) for i in items if i.confidence is not None and i.run_id is not None]
        for run_id, label in predicted:
            counts.count(run_id, label, sign)
        for run_id in {run_id for run_id, _label in predicted}:
            counts.count_image(run_id, sign)
    return counts
