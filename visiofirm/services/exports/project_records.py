"""One record per item with every task's objects, fields, columns and metadata: VisioFirm's own formats."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NotRequired

from pydantic import JsonValue
from typing_extensions import TypedDict

from visiofirm.annotypes import ExportSource, ProjectTask
from visiofirm.core.fields import load_values
from visiofirm.db.columns.definitions import list_columns
from visiofirm.db.columns.stored import stored_values
from visiofirm.db.engine import connection
from visiofirm.db.item_meta import metas_of
from visiofirm.db.project_schema import stored_document_fields
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation
from visiofirm.schema.document import (
    AgreementColumnSource,
    ColumnSource,
    FieldColumnSource,
    MetaColumnSource,
)
from visiofirm.schemas.images import ColumnValueOut
from visiofirm.services.exports.contents import read_contents
from visiofirm.services.exports.splits import Splits
from visiofirm.services.exports.video_frames import chosen_videos
from visiofirm.services.media.frames_in_file import FramesInFile, frames_in_file, join_same_pictures
from visiofirm.services.responses.stored import TimelineRow, timeline_items_for_export

Values = dict[str, JsonValue]


class ObjectRecord(TypedDict):
    task: str
    type: str
    label: str
    geometry: Values
    bbox: list[float] | None
    track_id: NotRequired[int]
    attributes: NotRequired[Values]
    text: NotRequired[str | None]
    reading_order: NotRequired[int | None]
    text_meta: NotRequired[Values | None]
    frame: NotRequired[int]
    seconds: NotRequired[float]


class TimelineRecord(TypedDict):
    task: str
    type: str
    label: str
    frame: int
    end_frame: NotRequired[int | None]
    seconds: float
    end_seconds: NotRequired[float | None]
    values: Values


class ItemRecord(TypedDict):
    item: str
    split: str
    width: int
    height: int
    objects: list[ObjectRecord]
    fields: NotRequired[Values]
    columns: NotRequired[dict[str, Values]]
    meta: NotRequired[Values]
    timeline: NotRequired[list[TimelineRecord]]
    duration: NotRequired[float]
    fps: NotRequired[float]
    frame_count: NotRequired[int]


def _object(task: ProjectTask, annotation: Annotation, of_track: Values | None = None) -> ObjectRecord:
    """``of_track`` has the values its track has as a whole, which go with its own."""
    kind = task.type
    extent = kind.extent(annotation)
    record: ObjectRecord = {
        "task": task.key,
        "type": kind.key,
        "label": annotation.label,
        "geometry": kind.geometry_of(annotation).model_dump(mode="json"),
        "bbox": list(extent.xywh) if extent is not None else None,
    }
    if annotation.track_id is not None:
        record["track_id"] = annotation.track_id
    if values := (of_track or {}) | load_values(annotation.attributes):
        record["attributes"] = values
    if annotation.text is not None:
        record["text"] = annotation.text
    if annotation.reading_order is not None:
        record["reading_order"] = annotation.reading_order
    if annotation.text_meta is not None:
        record["text_meta"] = annotation.meta
    return record


def _shown_columns(repo: ProjectRepository, *, version: bool = False) -> list[str]:
    """The columns a record has. A version's has none that name a task: those count today's labels."""

    def of_labels(source: ColumnSource) -> bool:
        if isinstance(source, AgreementColumnSource):
            return source.task is not None
        return not isinstance(source, (FieldColumnSource, MetaColumnSource))

    return [c.key for c in list_columns(repo.project_scope) if not (version and of_labels(c.source))]


@dataclass(frozen=True, slots=True)
class _Extras:
    """Fields, custom columns and metadata of some items, which are today's: no version holds any."""

    has_fields: bool
    has_columns: bool
    fields: dict[int, Values]
    columns: dict[int, dict[str, ColumnValueOut]]
    metas: dict[int, Values]

    def add_to(self, record: ItemRecord, item_id: int, timeline: Sequence[TimelineRecord] = ()) -> None:
        if self.has_fields:
            record["fields"] = self.fields.get(item_id, {})
        if self.has_columns:
            values = sorted(self.columns.get(item_id, {}).items())
            record["columns"] = {key: {"num": value.num, "text": value.text} for key, value in values}
        if timeline:
            record["timeline"] = list(timeline)
        if meta := self.metas.get(item_id):
            record["meta"] = meta


def _extras(repo: ExportSource, kind: Literal["image", "video"], ids: Sequence[int]) -> _Extras:
    scope = repo.live.project_scope
    with connection() as conn:
        fields, _weights = stored_document_fields(conn, scope.project_id)
        metas = metas_of(conn, kind, ids)
        answers = repo.live.answers.final_values(conn, kind, ids)
    keys = _shown_columns(repo.live, version=repo.is_version())
    columns = stored_values(scope, kind, ids, keys) if keys else {}
    return _Extras(bool(fields), bool(keys), answers, columns, metas)


def image_items(repo: ExportSource, splits: Splits) -> list[ItemRecord]:
    """One record per exported image, its objects in task order."""
    tasks = repo.tasks.all()
    contents = read_contents(repo, splits)
    chosen = [(split, record) for split, records in contents.splits.items() for record in records]
    extras = _extras(repo, "image", [record.image_id for _split, record in chosen])
    out: list[ItemRecord] = []
    for split, record in chosen:
        held = contents.of(record)
        item: ItemRecord = {
            "item": Path(record.path).name,
            "split": split,
            "width": record.width,
            "height": record.height,
            "objects": [_object(task, a) for task in tasks for a in held if a.task_id == task.task_id],
        }
        extras.add_to(item, record.image_id)
        out.append(item)
    return out


def video_items(repo: ProjectRepository, selected: Collection[str]) -> list[ItemRecord]:
    """One record per video, of all when none is selected: its objects per frame, in frames and seconds."""
    tasks: dict[int | None, ProjectTask] = {task.task_id: task for task in repo.tasks.all()}
    videos = chosen_videos(repo.videos.all(), selected)
    extras = _extras(repo, "video", [record.video_id for record in videos])
    out: list[ItemRecord] = []
    for record in videos:
        # The human ground truth, like the native video formats; predictions stay out.
        held = repo.videos.annotations(record.video_id)
        drawn = {n: [a for a in found if a.confidence is None] for n, found in held.items()}
        frames = frames_in_file(repo, record, [n for n, found in drawn.items() if found])
        join_same_pictures(record.name, drawn, frames.same_picture)
        tracks = {t.track_id: load_values(t.attributes) for t in repo.tracks.of_video(record.video_id)}
        fps = float(record.fps or 0.0)
        item: ItemRecord = {
            "item": record.name,
            "split": "train",
            "width": record.width,
            "height": record.height,
            "objects": [
                _framed(_object(tasks[a.task_id], a, tracks.get(a.track_id or 0)), frames, number)
                for number, found in sorted(drawn.items())
                for a in found
                if a.task_id in tasks
            ],
            "duration": round(float(record.duration), 3),
            "fps": round(fps, 3),
            "frame_count": frames.frame_count,
        }
        rows = timeline_items_for_export(repo, record.video_id, fps)
        extras.add_to(item, record.video_id, [_timed(row, frames) for row in rows])
        out.append(item)
    return out


def _framed(item: ObjectRecord, frames: FramesInFile, number: int) -> ObjectRecord:
    item["frame"] = frames.place(number)
    item["seconds"] = round(frames.times.start(number), 3)
    return item


def _timed(row: TimelineRow, frames: FramesInFile) -> TimelineRecord:
    """An event or a segment, in frames and seconds."""
    item: TimelineRecord = {
        "task": row["task"],
        "type": str(row["kind"]),
        "label": row["label"],
        "frame": frames.place(row["frame"]),
        "seconds": round(frames.times.start(row["frame"]), 3),
        "values": row["values"],
    }
    if row["end_frame"] is not None:
        item["end_frame"] = frames.place(row["end_frame"])
        item["end_seconds"] = round(frames.times.start(row["end_frame"]), 3)
    return item
