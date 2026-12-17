"""VisioFirm's own export: every task of every item, in one file.

The native formats (COCO, YOLO...) are each one task's, for training. This
one carries the whole project so nothing is lost on the way out: one record
per item with each task's objects, their geometry as the task's type
describes it (``GET /annotation-types``), and ``tasks.json`` naming every
task with its type, options and classes.

* ``VISIOFIRM_JSONL``: ``visiofirm.jsonl``, one JSON line per item. Base install.
* ``VISIOFIRM_PARQUET``: ``visiofirm.parquet``, one row per item. Needs the
  ``[parquet]`` extra (pyarrow).
"""

from __future__ import annotations

import json
import os
import zipfile
from collections.abc import Sequence
from io import BytesIO
from pathlib import Path
from typing import NotRequired, TypedDict

from pydantic import JsonValue

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, ProjectTask
from visiofirm.errors import ValidationFailed
from visiofirm.utils.export_utils import _context

UNIFIED_FORMATS = ("VISIOFIRM_JSONL", "VISIOFIRM_PARQUET")
PARQUET_HINT = "pip install 'visiofirm[parquet]'"


class ObjectRecord(TypedDict):
    task: str
    type: str
    label: str
    geometry: dict[str, JsonValue]
    bbox: list[float] | None
    attributes: NotRequired[dict[str, JsonValue]]
    text: NotRequired[str | None]
    reading_order: NotRequired[int | None]
    text_meta: NotRequired[dict[str, JsonValue] | None]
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
    values: dict[str, JsonValue]


class ItemRecord(TypedDict):
    item: str
    split: str
    width: int
    height: int
    objects: list[ObjectRecord]
    fields: NotRequired[dict[str, JsonValue]]
    columns: NotRequired[dict[str, dict[str, JsonValue]]]
    meta: NotRequired[dict[str, JsonValue]]
    timeline: NotRequired[list[TimelineRecord]]
    duration: NotRequired[float]
    fps: NotRequired[float]
    frame_count: NotRequired[int]


def _object(task: ProjectTask, annotation: Annotation) -> ObjectRecord:
    from visiofirm.fields import load_values

    kind = task.type
    extent = kind.extent(annotation)
    record: ObjectRecord = {
        "task": task.key,
        "type": kind.key,
        "label": annotation.label,
        "geometry": kind.geometry_of(annotation).model_dump(mode="json"),
        "bbox": list(extent.xywh) if extent is not None else None,
    }
    if annotation.attributes:
        record["attributes"] = load_values(annotation.attributes)
    if annotation.text is not None:
        record["text"] = annotation.text
    if annotation.reading_order is not None:
        record["reading_order"] = annotation.reading_order
    if annotation.text_meta is not None:
        record["text_meta"] = annotation.meta
    return record


def _image_extras(
    repo: ProjectRepository, image_ids: Sequence[int]
) -> tuple[dict, dict, dict, dict, bool, bool, bool]:
    """Fields, metadata and custom column values for a batch of images."""
    from sqlalchemy import select

    from visiofirm.db.engine import among, connection
    from visiofirm.db.tables import image, item_response, project_column
    from visiofirm.fields import load_values
    from visiofirm.schema.store import load_meta, stored_document_fields
    from visiofirm.services import columns as columns_service

    with connection() as conn:
        field_defs, _weights = stored_document_fields(conn, repo.project_id)
        has_columns = bool(
            conn.execute(
                select(project_column.c.id).where(project_column.c.project_id == repo.project_id).limit(1)
            ).first()
        )
        meta_map = {
            int(row["id"]): load_meta(row["meta"])
            for row in conn.execute(
                select(image.c.id, image.c.meta).where(among(image.c.id, image_ids))
            ).mappings()
        }
        response_map: dict[int, dict[str, JsonValue]] = {}
        for row in conn.execute(
            select(item_response.c.image_id, item_response.c["values"]).where(
                among(item_response.c.image_id, image_ids), item_response.c.set_id == 0
            )
        ).mappings():
            response_map[int(row["image_id"])] = load_values(row["values"])
    column_map = columns_service.values_for_images(repo, list(image_ids), None) if has_columns else {}
    return field_defs, meta_map, response_map, column_map, bool(field_defs), has_columns, bool(meta_map)


def _add_extras(
    record: dict,
    image_id: int,
    meta_map: dict,
    response_map: dict,
    column_map: dict,
    *,
    has_fields: bool,
    has_columns: bool,
) -> None:
    if has_fields:
        record["fields"] = response_map.get(image_id, {})
    if has_columns:
        values = column_map.get(image_id, {})
        record["columns"] = {
            key: {"num": value.num, "text": value.text} for key, value in sorted(values.items())
        }
    meta = meta_map.get(image_id, {})
    if meta:
        record["meta"] = meta


def items(repo: ProjectRepository, splits: dict[str, list[str]]) -> list[ItemRecord]:
    """One record per exported item, its objects in task order, plus fields, columns and metadata."""
    tasks = repo.tasks()
    context = _context(repo, splits)
    pairs = [(split, record) for split, records in context.splits.items() for record in records]
    image_ids = [record.image_id for _split, record in pairs]
    field_defs, meta_map, response_map, column_map, has_fields, has_columns, _any_meta = _image_extras(
        repo, image_ids
    )
    out: list[ItemRecord] = []
    for split, record in pairs:
        base: dict = {
            "item": os.path.basename(record.path),
            "split": split,
            "width": record.width,
            "height": record.height,
            "objects": [
                _object(task, a) for task in tasks for a in context.of(record) if a.task_id == task.task_id
            ],
        }
        _add_extras(
            base,
            record.image_id,
            meta_map,
            response_map,
            column_map,
            has_fields=has_fields,
            has_columns=has_columns,
        )
        out.append(base)  # type: ignore[arg-type]
    return out


def video_items(repo: ProjectRepository, selected_videos: Sequence[str] | None = None) -> list[ItemRecord]:
    """One record per video: objects per frame (in frames and seconds), timeline, fields, columns, metadata."""
    from sqlalchemy import select

    from visiofirm.db.engine import among, connection
    from visiofirm.db.tables import item_response, project_column
    from visiofirm.db.tables import video as video_table
    from visiofirm.fields import load_values
    from visiofirm.schema.store import load_meta, stored_document_fields
    from visiofirm.services import columns as columns_service
    from visiofirm.services import responses as responses_service

    tasks = repo.tasks()
    task_by_id = {task.task_id: task for task in tasks}
    with connection() as conn:
        field_defs, _weights = stored_document_fields(conn, repo.project_id)
        has_columns = bool(
            conn.execute(
                select(project_column.c.id).where(project_column.c.project_id == repo.project_id).limit(1)
            ).first()
        )
    videos = repo.videos()
    if selected_videos:
        wanted = set(selected_videos) | {str(Path(path).resolve()) for path in selected_videos}
        videos = [v for v in videos if Path(v.path).name in wanted or str(Path(v.path).resolve()) in wanted]
    ids = [video.video_id for video in videos]
    column_map = columns_service.values_for_videos(repo, ids, None) if has_columns else {}
    with connection() as conn:
        responses = {
            int(row["video_id"]): load_values(row["values"])
            for row in conn.execute(
                select(item_response.c.video_id, item_response.c["values"]).where(
                    among(item_response.c.video_id, ids), item_response.c.set_id == 0
                )
            ).mappings()
        }
        metas = {
            int(row["id"]): load_meta(row["meta"])
            for row in conn.execute(
                select(video_table.c.id, video_table.c.meta).where(among(video_table.c.id, ids))
            ).mappings()
        }
    out: list[ItemRecord] = []
    for video_record in videos:
        fps = float(video_record.fps or 0.0)
        rate = fps if fps > 0 else 25.0
        frame_annotations = repo.video_annotations(video_record.video_id)
        objects: list[ObjectRecord] = []
        for frame_number in sorted(frame_annotations):
            for annotation in frame_annotations[frame_number]:
                if annotation.confidence is not None:
                    # Unified export carries the human ground truth, like the
                    # native video formats; predictions stay out.
                    continue
                task = task_by_id.get(annotation.task_id) if annotation.task_id is not None else None
                if task is None or annotation.task_id not in task_by_id:
                    continue
                item = _object(task, annotation)
                item["frame"] = int(frame_number)
                item["seconds"] = round(frame_number / rate, 3)
                objects.append(item)
        timeline_rows = responses_service.timeline_items_for_export(repo, video_record.video_id, fps)
        timeline: list[TimelineRecord] = []
        for row in timeline_rows:
            frame = int(row["frame"])
            entry: TimelineRecord = {
                "task": str(row["task"]),
                "type": str(row["kind"]),
                "label": str(row["label"]),
                "frame": frame,
                "seconds": round(frame / rate, 3),
                "values": dict(row.get("values") or {}),
            }
            end = row.get("end_frame")
            if end is not None:
                entry["end_frame"] = int(end)
                entry["end_seconds"] = round(int(end) / rate, 3)
            timeline.append(entry)
        record: dict = {
            "item": video_record.name,
            "split": "train",
            "width": video_record.width,
            "height": video_record.height,
            "objects": objects,
            "duration": round(float(video_record.duration), 3),
            "fps": round(fps, 3),
            "frame_count": int(video_record.frame_count),
        }
        if field_defs:
            record["fields"] = responses.get(video_record.video_id, {})
        if has_columns:
            values = column_map.get(video_record.video_id, {})
            record["columns"] = {
                key: {"num": value.num, "text": value.text} for key, value in sorted(values.items())
            }
        if timeline:
            record["timeline"] = timeline
        meta = metas.get(video_record.video_id, {})
        if meta:
            record["meta"] = meta
        out.append(record)  # type: ignore[arg-type]
    return out


def _manifest(repo: ProjectRepository) -> str:
    from visiofirm.services.annotation_tasks import list_tasks

    fields = {"key", "name", "type", "type_version", "config", "classes", "class_schemas"}
    return json.dumps([task.model_dump(mode="json", include=fields) for task in list_tasks(repo)], indent=2)


def _schema_member(repo: ProjectRepository) -> tuple[str, bytes] | None:
    """The current project.json, when it says more than tasks.json: fields, columns, weights, class keys."""
    from visiofirm.schema.service import read_schema

    doc = read_schema(repo)
    keyed = any(cls.hotkey for task in doc.tasks for cls in task.classes)
    if not (doc.fields or doc.columns or doc.field_weights or keyed):
        return None
    return "project.json", json.dumps(doc.model_dump(mode="json", exclude_none=True), indent=2).encode()


def _jsonl(records: list[ItemRecord]) -> bytes:
    """Geometry nested as JSON objects: the file is read line by line, not as a table."""
    lines = [json.dumps(record, separators=(",", ":")) for record in records]
    return ("\n".join(lines) + "\n").encode() if lines else b""


def _parquet(records: list[ItemRecord]) -> bytes:
    """Geometry as a JSON string per object: one column type whatever each type's shape."""
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        raise ValidationFailed(f"Parquet export needs pyarrow: {PARQUET_HINT}") from None
    rows = [
        {**record, "objects": [{**o, "geometry": json.dumps(o["geometry"])} for o in record["objects"]]}
        for record in records
    ]
    buffer = BytesIO()
    try:
        pq.write_table(pa.Table.from_pylist(rows), buffer)
        return buffer.getvalue()
    except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError):
        # Optional nested fields (responses, columns, metadata, timeline) can
        # have different shapes per row; the fallback encodes those as JSON.
        buffer = BytesIO()
        extra_keys = ("fields", "columns", "meta", "timeline")
        flat: list[dict] = []
        for row in rows:
            copy = dict(row)
            for key in extra_keys:
                if key in copy and copy[key] is not None:
                    copy[key] = json.dumps(copy[key], separators=(",", ":"))
            objects = []
            for obj in copy.get("objects", []):
                item = dict(obj)
                for key in ("attributes", "text_meta"):
                    if key in item and item[key] is not None:
                        item[key] = json.dumps(item[key], separators=(",", ":"))
                objects.append(item)
            copy["objects"] = objects
            flat.append(copy)
        pq.write_table(pa.Table.from_pylist(flat), buffer)
        return buffer.getvalue()


def generate_unified_export(repo: ProjectRepository, splits: dict[str, list[str]], format: str) -> BytesIO:
    records = items(repo, splits)
    name, data = (
        ("visiofirm.jsonl", _jsonl(records))
        if format == "VISIOFIRM_JSONL"
        else ("visiofirm.parquet", _parquet(records))
    )
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
        archive.writestr("tasks.json", _manifest(repo))
        extra = _schema_member(repo)
        if extra is not None:
            archive.writestr(*extra)
    buffer.seek(0)
    return buffer


def generate_unified_video_export(
    repo: ProjectRepository, format: str, selected_videos: Sequence[str] | None = None
) -> BytesIO:
    records = video_items(repo, selected_videos)
    name, data = (
        ("visiofirm.jsonl", _jsonl(records))
        if format == "VISIOFIRM_JSONL"
        else ("visiofirm.parquet", _parquet(records))
    )
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
        archive.writestr("tasks.json", _manifest(repo))
        extra = _schema_member(repo)
        if extra is not None:
            archive.writestr(*extra)
    buffer.seek(0)
    return buffer
