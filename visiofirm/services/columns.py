"""Custom grid columns: definitions, materialised values and recompute.

At most :data:`MAX_COLUMNS` (10) per project. Each column's value for an item
is stored in ``column_value`` (``num`` for sorting and number and date
filters, ``text`` for display and choice/text filters), so sorting and filtering 100k images is
an indexed query. Item saves refresh the item's values; a definition change
recomputes the project through a background job (``recompute_columns``).
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from statistics import fmean
from typing import Any

from pydantic import JsonValue
from sqlalchemy import Connection, delete, insert, null, select, update
from sqlalchemy.engine import RowMapping

from visiofirm import actor, events
from visiofirm.db.engine import among, atomic, connection, lock_rows, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import (
    _now,
    annotation,
    annotation_set,
    column_value,
    frame,
    image,
    item_response,
    project_class,
    project_column,
    project_task,
    set_annotation,
    timeline_item,
    video,
)
from visiofirm.domain import Annotation, Media
from visiofirm.errors import Conflict, LimitExceeded, NotFound, ValidationFailed
from visiofirm.fields import (
    DATE_TYPES,
    AttributeDef,
    clean_value,
    instant_or_none,
    load_attribute_schema,
    load_values,
)
from visiofirm.schema.document import (
    AggregateColumnSource,
    AgreementColumnSource,
    ColumnDoc,
    ColumnSource,
    CountColumnSource,
    FieldColumnSource,
    MetaColumnSource,
    PredictionColumnSource,
)
from visiofirm.schemas import ColumnCreate, ColumnUpdate, ColumnValueOut, ProjectColumnOut
from visiofirm.services import field_agreement
from visiofirm.services.agreement import f1 as annotation_f1
from visiofirm.services.jobs import JobBackend, JobHandle


def slug_key(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not slug:
        slug = "column"
    if slug[0].isdigit():
        slug = f"col_{slug}"
    return slug[:64]


def _parse_source(raw: str) -> ColumnSource:
    return ColumnDoc.model_validate({"key": "x", "name": "x", "source": json.loads(raw)}).source


def _dump_source(source: ColumnSource) -> str:
    return json.dumps(source.model_dump(mode="json", exclude_none=True), separators=(",", ":"))


def _out(row: RowMapping) -> ProjectColumnOut:
    return ProjectColumnOut(
        id=row["id"],
        key=row["key"],
        name=row["name"],
        source=_parse_source(row["source"]),
        format=row["format"],
        position=row["position"],
        sortable=bool(row["sortable"]),
        filterable=bool(row["filterable"]),
        show_in_grid=bool(row["show_in_grid"]),
        show_in_editor=bool(row["show_in_editor"]),
    )


def _validate_source(
    source: ColumnSource,
    doc: Any,
    *,
    run_ids: set[str] | None = None,
) -> None:
    tasks = {task.key: task for task in doc.tasks}
    fields = {defn.key: defn for defn in doc.fields}
    if isinstance(source, FieldColumnSource):
        if source.field not in fields:
            raise ValidationFailed("A column source names an unknown item field", field=source.field)
    elif isinstance(source, MetaColumnSource):
        return
    elif isinstance(source, CountColumnSource):
        task = tasks.get(source.task)
        if task is None:
            raise ValidationFailed("A column source names an unknown task", task=source.task)
        if source.cls is not None and source.cls not in {c.name for c in task.classes}:
            raise ValidationFailed("The task has no such class", task=source.task, cls=source.cls)
    elif isinstance(source, AgreementColumnSource):
        if (source.task is None) == (source.field is None):
            raise ValidationFailed("An agreement column needs exactly one of task or item field")
        if source.task is not None and source.task not in tasks:
            raise ValidationFailed("An agreement column names an unknown task", task=source.task)
        if source.field is not None and source.field not in fields:
            raise ValidationFailed("An agreement column names an unknown item field", field=source.field)
    elif isinstance(source, AggregateColumnSource):
        task = tasks.get(source.task)
        if task is None:
            raise ValidationFailed("An aggregate column names an unknown task", task=source.task)
        if source.cls is not None:
            classes = {c.name: c for c in task.classes}
            if source.cls not in classes:
                raise ValidationFailed("The task has no such class", task=source.task, cls=source.cls)
        if source.op in ("mean", "sum", "min", "max", "ratio"):
            if not source.field:
                raise ValidationFailed("This aggregate needs an attribute field", op=source.op)
            classes = [c for c in task.classes if source.cls is None or c.name == source.cls]
            if not any(source.field in {a.key for a in c.attributes} for c in classes):
                raise ValidationFailed(
                    "The task's classes have no such attribute", task=source.task, field=source.field
                )
    elif isinstance(source, PredictionColumnSource):
        if source.task not in tasks:
            raise ValidationFailed("A prediction column names an unknown task", task=source.task)
        if source.run_id is not None and run_ids is not None and source.run_id not in run_ids:
            raise ValidationFailed("The prediction column names an unknown run", run_id=source.run_id)


def list_columns(repo: ProjectRepository) -> list[ProjectColumnOut]:
    with connection() as conn:
        rows = (
            conn.execute(
                select(project_column)
                .where(project_column.c.project_id == repo.project_id)
                .order_by(project_column.c.position, project_column.c.id)
            )
            .mappings()
            .all()
        )
    return [_out(row) for row in rows]


def _require_row(conn: Connection, project_id: int, key: str) -> RowMapping:
    row = (
        conn.execute(
            select(project_column).where(
                project_column.c.project_id == project_id, project_column.c.key == key
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFound("Column not found", column=key)
    return row


def create_column(repo: ProjectRepository, body: ColumnCreate) -> ProjectColumnOut:
    from visiofirm.schema.service import build_document
    from visiofirm.services import runs

    doc = build_document(repo)
    _validate_source(body.source, doc, run_ids=runs.known_run_ids(repo))
    with transaction() as conn:
        existing = (
            conn.execute(select(project_column).where(project_column.c.project_id == repo.project_id))
            .mappings()
            .all()
        )
        if len(existing) >= 10:
            raise LimitExceeded("A project has at most 10 custom columns", limit=10, existing=len(existing))
        key = body.key or slug_key(body.name)
        if any(row["key"] == key for row in existing):
            raise Conflict("A column with this key already exists", column=key)
        doc_column = ColumnDoc.model_validate(
            {
                "key": key,
                "name": body.name,
                "source": body.source,
                "format": body.format,
                "show_in_grid": body.show_in_grid,
                "show_in_editor": body.show_in_editor,
            }
        )
        fmt = body.format or doc.resolve_format(doc_column)
        position = body.position
        if position is None:
            position = max((int(row["position"]) for row in existing), default=-1) + 1
        row_id = conn.execute(
            insert(project_column).values(
                project_id=repo.project_id,
                key=key,
                name=body.name,
                source=_dump_source(body.source),
                format=fmt,
                position=position,
                sortable=body.sortable,
                filterable=body.filterable,
                show_in_grid=body.show_in_grid,
                show_in_editor=body.show_in_editor,
                created_at=_now(),
            )
        ).inserted_primary_key[0]
        row = conn.execute(select(project_column).where(project_column.c.id == row_id)).mappings().one()
    events.emit("column.created", project_id=repo.project_id, target=key, name=body.name)
    return _out(row)


def update_column(
    repo: ProjectRepository,
    key: str,
    body: ColumnUpdate,
) -> tuple[ProjectColumnOut, bool]:
    """Update a column; returns it and whether its definition changed (needs a recompute)."""
    from visiofirm.schema.service import build_document
    from visiofirm.services import runs

    doc = build_document(repo)
    run_ids = runs.known_run_ids(repo)
    with transaction() as conn:
        row = _require_row(conn, repo.project_id, key)
        values: dict[str, Any] = {}
        changed_definition = False
        if body.name is not None:
            values["name"] = body.name
        source: ColumnSource = _parse_source(row["source"])
        if body.source is not None:
            _validate_source(body.source, doc, run_ids=run_ids)
            source = body.source
            values["source"] = _dump_source(body.source)
            changed_definition = changed_definition or _dump_source(body.source) != row["source"]
        format_value = row["format"]
        if body.format is not None:
            format_value = body.format
            changed_definition = changed_definition or body.format != row["format"]
        elif body.source is not None:
            doc_column = ColumnDoc.model_validate(
                {"key": key, "name": body.name or row["name"], "source": source, "format": None}
            )
            derived = doc.resolve_format(doc_column)
            if derived != row["format"]:
                format_value = derived
                changed_definition = True
        values["format"] = format_value
        for field_name in ("position", "sortable", "filterable", "show_in_grid", "show_in_editor"):
            incoming = getattr(body, field_name)
            if incoming is not None:
                values[field_name] = incoming
        if values:
            values["updated_at"] = _now()
            conn.execute(update(project_column).where(project_column.c.id == row["id"]).values(**values))
        updated = (
            conn.execute(select(project_column).where(project_column.c.id == row["id"])).mappings().one()
        )
    events.emit("column.updated", project_id=repo.project_id, target=key, definition=changed_definition)
    return _out(updated), changed_definition


def delete_column(repo: ProjectRepository, key: str) -> None:
    with transaction() as conn:
        row = _require_row(conn, repo.project_id, key)
        conn.execute(delete(project_column).where(project_column.c.id == row["id"]))
    events.emit("column.deleted", project_id=repo.project_id, target=key)


# --------------------------------------------------------------- materialisation
@dataclass(slots=True)
class _TaskInfo:
    task_id: int
    key: str
    type_key: str
    timeline: bool
    classes: dict[str, list[AttributeDef]] = field(default_factory=dict)


@dataclass(slots=True)
class _Snapshot:
    fields: list[AttributeDef]
    fields_by_key: dict[str, AttributeDef]
    tasks_by_key: dict[str, _TaskInfo]
    task_key_by_id: dict[int, str]
    columns: list[tuple[RowMapping, ColumnSource]]
    meta: dict[tuple[str, int], dict[str, JsonValue]]
    # (kind, item_id) -> human annotations: (task_key, label, attributes, text)
    annotations: dict[tuple[str, int], list[tuple[str, str, dict[str, JsonValue], str | None]]]
    # (kind, item_id) -> prediction rows: (task_key, confidence, origin, run_id)
    predictions: dict[tuple[str, int], list[tuple[str, float, str | None, str | None]]]
    # video_id -> timeline items: (task_key, kind, label, values)
    timeline: dict[int, list[tuple[str, str, str, dict[str, JsonValue]]]]
    # (kind, item_id) -> set_id -> values
    responses: dict[tuple[str, int], dict[int, dict[str, JsonValue]]]
    # image set records: image_id -> list[(set_id, status)]
    sets: dict[int, list[tuple[int, str]]]
    # set_id -> list[Annotation]
    set_annotations: dict[int, list[Annotation]]
    # image_id -> final annotations; both only for images people annotated apart, when agreement is asked
    final_annotations: dict[int, list[Annotation]]
    fps: dict[int, float]


def _task_infos(
    conn: Connection, project_id: int, media: Media
) -> tuple[dict[str, _TaskInfo], dict[int, str]]:
    from visiofirm.annotypes import get_type

    rows = (
        conn.execute(
            select(project_task)
            .where(project_task.c.project_id == project_id)
            .order_by(project_task.c.position)
        )
        .mappings()
        .all()
    )
    by_key: dict[str, _TaskInfo] = {}
    by_id: dict[int, str] = {}
    for row in rows:
        kind = get_type(row["type_key"])
        by_id[row["id"]] = row["key"]
        if row["archived_at"] is not None:
            continue
        by_key[row["key"]] = _TaskInfo(
            task_id=row["id"], key=row["key"], type_key=row["type_key"], timeline=kind.scope == "timeline"
        )
    class_rows = (
        conn.execute(
            select(project_class)
            .where(project_class.c.project_id == project_id)
            .order_by(project_class.c.position)
        )
        .mappings()
        .all()
    )
    for row in class_rows:
        key = by_id.get(row["task_id"])
        info = by_key.get(key) if key else None
        if info is not None:
            attrs = load_attribute_schema(row["attributes"], media=media)
            info.classes[row["name"]] = attrs
    return by_key, by_id


def _columns_rows_conn(conn: Connection, project_id: int) -> list[RowMapping]:
    return list(
        conn.execute(
            select(project_column)
            .where(project_column.c.project_id == project_id)
            .order_by(project_column.c.position, project_column.c.id)
        )
        .mappings()
        .all()
    )


def _load_snapshot(conn: Connection, repo: ProjectRepository, kind: str, ids: Sequence[int]) -> _Snapshot:
    """Everything the columns of these images (or videos) are computed from, in a fixed number of queries."""
    from visiofirm.schema.store import load_meta, stored_document_fields

    fields, _weights = stored_document_fields(conn, repo.project_id)
    tasks_by_key, task_key_by_id = _task_infos(conn, repo.project_id, repo.setup_type.media)
    columns = [(row, _parse_source(row["source"])) for row in _columns_rows_conn(conn, repo.project_id)]

    # Fields and metadata are on the item itself: a project with only those never reads its objects.
    drawn = any(not isinstance(source, (FieldColumnSource, MetaColumnSource)) for _, source in columns)

    meta: dict[tuple[str, int], dict[str, JsonValue]] = {}
    annotations: dict[tuple[str, int], list[tuple[str, str, dict[str, JsonValue], str | None]]] = {}
    predictions: dict[tuple[str, int], list[tuple[str, float, str | None, str | None]]] = {}
    final_annotations: dict[int, list[Annotation]] = {}
    fps: dict[int, float] = {}
    timeline: dict[int, list[tuple[str, str, str, dict[str, JsonValue]]]] = {}
    sets: dict[int, list[tuple[int, str]]] = {}
    set_annotations: dict[int, list[Annotation]] = {}
    # What most columns read of an object. Its geometry, a label map's pixels say, is slow to read.
    of_objects = [
        annotation.c[name]
        for name in ("image_id", "task_id", "label", "confidence", "attributes", "text", "origin", "run_id")
    ]

    def add(key: tuple[str, int], row: RowMapping) -> None:
        task_key = task_key_by_id.get(row["task_id"], "")
        if row["confidence"] is None:
            annotations.setdefault(key, []).append(
                (task_key, row["label"], load_values(row["attributes"]), row["text"])
            )
        else:
            predictions.setdefault(key, []).append(
                (task_key, float(row["confidence"]), row["origin"], row["run_id"])
            )

    if kind == "image":
        owned = image.c.project_id == repo.project_id
        for row in conn.execute(
            select(image.c.id, image.c.meta).where(owned, among(image.c.id, ids))
        ).mappings():
            meta[("image", row["id"])] = load_meta(row["meta"])
    if kind == "image" and drawn:
        for row in conn.execute(
            select(*of_objects)
            .join(image, image.c.id == annotation.c.image_id)
            .where(owned, among(annotation.c.image_id, ids))
            .order_by(annotation.c.id)
        ).mappings():
            add(("image", row["image_id"]), row)
        of_these = (owned, among(annotation_set.c.image_id, ids))
        for row in conn.execute(
            select(annotation_set.c.id, annotation_set.c.image_id, annotation_set.c.status)
            .join(image, image.c.id == annotation_set.c.image_id)
            .where(*of_these)
            .order_by(annotation_set.c.id)
        ).mappings():
            sets.setdefault(row["image_id"], []).append((row["id"], row["status"]))
    if sets and any(isinstance(source, AgreementColumnSource) and source.task for _, source in columns):
        for row in conn.execute(
            select(annotation)
            .where(among(annotation.c.image_id, sets), annotation.c.confidence.is_(None))
            .order_by(annotation.c.id)
        ).mappings():
            final_annotations.setdefault(row["image_id"], []).append(Annotation.from_row(row))
        for row in conn.execute(
            select(
                set_annotation,
                annotation_set.c.image_id,
                annotation_set.c.owner_id.label("user_id"),
                null().label("confidence"),
            )
            .join(annotation_set, annotation_set.c.id == set_annotation.c.set_id)
            .where(among(annotation_set.c.image_id, sets))
            .order_by(set_annotation.c.id)
        ).mappings():
            set_annotations.setdefault(row["set_id"], []).append(Annotation.from_row(row))
    if kind == "video":
        chosen = (video.c.project_id == repo.project_id, among(video.c.id, ids))
        for row in conn.execute(select(video.c.id, video.c.meta, video.c.fps).where(*chosen)).mappings():
            meta[("video", row["id"])] = load_meta(row["meta"])
            fps[row["id"]] = float(row["fps"] or 0.0)
    if kind == "video" and drawn:
        for row in conn.execute(
            select(*of_objects, frame.c.video_id.label("vid"))
            .join(frame, frame.c.image_id == annotation.c.image_id)
            .join(video, video.c.id == frame.c.video_id)
            .where(*chosen)
            .order_by(annotation.c.id)
        ).mappings():
            add(("video", row["vid"]), row)
        for row in conn.execute(
            select(timeline_item)
            .join(video, video.c.id == timeline_item.c.video_id)
            .where(*chosen)
            .order_by(timeline_item.c.frame, timeline_item.c.id)
        ).mappings():
            timeline.setdefault(row["video_id"], []).append(
                (
                    task_key_by_id.get(row["task_id"], ""),
                    row["kind"],
                    row["label"],
                    load_values(row["values"]),
                )
            )

    responses: dict[tuple[str, int], dict[int, dict[str, JsonValue]]] = {}
    answered = item_response.c.image_id if kind == "image" else item_response.c.video_id
    for row in conn.execute(select(item_response).where(among(answered, ids))).mappings():
        key = (kind, row["image_id"] if kind == "image" else row["video_id"])
        responses.setdefault(key, {})[int(row["set_id"])] = load_values(row["values"])

    return _Snapshot(
        fields=fields,
        fields_by_key={defn.key: defn for defn in fields},
        tasks_by_key=tasks_by_key,
        task_key_by_id=task_key_by_id,
        columns=columns,
        meta=meta,
        annotations=annotations,
        predictions=predictions,
        timeline=timeline,
        responses=responses,
        sets=sets,
        set_annotations=set_annotations,
        final_annotations=final_annotations,
        fps=fps,
    )


def _format_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.4g}"


def _percent(value: float) -> str:
    return f"{round(value * 100)}%"


def _truthy(value: JsonValue | None) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, (list, tuple, dict, str)):
        return bool(value)
    return False


def _field_value_parts(
    defn: AttributeDef, value: JsonValue | None, fmt: str
) -> tuple[float | None, str | None]:
    if value is None:
        return None, None
    if defn.type in ("bool", "boolean"):
        return (1.0 if value else 0.0), ("true" if value else "false")
    if defn.type in ("number", "count", "rating"):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            num = float(value)
            if fmt == "percent":
                return num, _percent(num)
            return num, _format_number(num)
        return None, str(value)
    if defn.type == "multi":
        if isinstance(value, list):
            return None, ", ".join(str(item) for item in value)
        return None, str(value)
    text = str(value)
    return None, text


def _item_response_values(snap: _Snapshot, kind: str, item_id: int) -> dict[str, JsonValue]:
    stored = dict(snap.responses.get((kind, item_id), {}).get(0, {}))
    meta = snap.meta.get((kind, item_id), {})
    values: dict[str, JsonValue] = {}
    for defn in snap.fields:
        if defn.key in stored:
            values[defn.key] = stored[defn.key]
        else:
            if defn.default_from is not None:
                source = defn.default_from[len("meta.") :]
                if source in meta and meta[source] is not None:
                    try:
                        values[defn.key] = clean_value(defn, meta[source])
                    except ValueError:
                        pass
            elif defn.default is not None:
                try:
                    values[defn.key] = clean_value(defn, defn.default)
                except ValueError:
                    pass
    values.update(stored)
    return values


def _meta_parts(value: JsonValue, fmt: str) -> tuple[float | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, bool):
        return (1.0 if value else 0.0), ("true" if value else "false")
    if isinstance(value, (int, float)):
        num = float(value)
        return num, (_format_number(num) if fmt != "percent" else _percent(num))
    if isinstance(value, (list, dict)):
        return None, json.dumps(value, separators=(",", ":"), sort_keys=True)
    return None, str(value)


def _task_agreement(
    snap: _Snapshot, column: AgreementColumnSource, item_kind: str, item_id: int
) -> float | None:
    if item_kind != "image" or column.task is None:
        return None
    task = snap.tasks_by_key.get(column.task)
    if task is None:
        return None
    submitted = [set_id for set_id, status in snap.sets.get(item_id, []) if status == "submitted"]
    participants = [
        [a for a in snap.set_annotations.get(set_id, []) if a.task_id == task.task_id] for set_id in submitted
    ]
    final = [a for a in snap.final_annotations.get(item_id, []) if a.task_id == task.task_id]
    if len(participants) < 2 and final:
        participants.append(final)
    if len(participants) < 2:
        return None
    scores = [
        annotation_f1(participants[i], participants[j]) for i, j in combinations(range(len(participants)), 2)
    ]
    return fmean(scores) if scores else None


def _field_agreement(
    snap: _Snapshot, column: AgreementColumnSource, item_kind: str, item_id: int
) -> float | None:
    if column.field is None:
        return None
    defn = snap.fields_by_key.get(column.field)
    if defn is None:
        return None
    responses = snap.responses.get((item_kind, item_id), {})
    if item_kind == "image":
        submitted = [set_id for set_id, status in snap.sets.get(item_id, []) if status == "submitted"]
        ids = [set_id for set_id in submitted if set_id in responses]
        if len(ids) < 2 and 0 in responses:
            ids.append(0)
    else:
        ids = list(responses)
    if len(ids) < 2:
        return None
    scores = [
        field_agreement.field_score(defn, responses[ids[i]].get(defn.key), responses[ids[j]].get(defn.key))
        for i, j in combinations(range(len(ids)), 2)
    ]
    return fmean(scores) if scores else None


def _aggregate(
    snap: _Snapshot, source: AggregateColumnSource, item_kind: str, item_id: int
) -> tuple[float | None, str | None]:
    task = snap.tasks_by_key.get(source.task)
    if task is None:
        return None, None
    if task.timeline:
        entries = [
            (label, values)
            for task_key, _kind, label, values in snap.timeline.get(item_id, [])
            if task_key == source.task and (source.cls is None or label == source.cls)
        ]
        texts = [None] * len(entries)
    else:
        entries = [
            (label, attrs)
            for task_key, label, attrs, _text in snap.annotations.get((item_kind, item_id), [])
            if task_key == source.task and (source.cls is None or label == source.cls)
        ]
        texts = [
            text
            for task_key, label, _attrs, text in snap.annotations.get((item_kind, item_id), [])
            if task_key == source.task and (source.cls is None or label == source.cls)
        ]
    n = len(entries)
    if source.op == "count":
        return float(n), str(n)
    if source.op == "text_count":
        count = sum(1 for text in texts if text and text.strip())
        return float(count), str(count)
    if source.op == "text_ratio":
        count = sum(1 for text in texts if text and text.strip())
        ratio = (count / n) if n else None
        return ratio, (f"{count} / {n}" if n else "–")
    if not source.field:
        return None, None
    numeric: list[float] = []
    truthy = 0
    for _label, attrs in entries:
        raw = attrs.get(source.field)
        if raw is None:
            continue
        if _truthy(raw):
            truthy += 1
        if isinstance(raw, bool):
            numeric.append(1.0 if raw else 0.0)
        elif isinstance(raw, (int, float)):
            numeric.append(float(raw))
    if source.op == "ratio":
        ratio = (truthy / n) if n else None
        return ratio, (f"{truthy} / {n}" if n else "–")
    if not numeric:
        return None, None
    if source.op == "sum":
        value = float(sum(numeric))
    elif source.op == "min":
        value = min(numeric)
    elif source.op == "max":
        value = max(numeric)
    else:
        value = fmean(numeric)
    return value, _format_number(value)


def _prediction_stat(
    snap: _Snapshot, source: PredictionColumnSource, item_kind: str, item_id: int
) -> float | None:
    confidences = [
        confidence
        for task_key, confidence, _origin, run_id in snap.predictions.get((item_kind, item_id), [])
        if task_key == source.task and (source.run_id is None or run_id == source.run_id)
    ]
    if source.stat == "count":
        return float(len(confidences))
    if not confidences:
        return None
    if source.stat == "max_confidence":
        return max(confidences)
    if source.stat == "min_confidence":
        return min(confidences)
    return fmean(confidences)


def _value(num: float | None, text: str | None, fmt: str) -> ColumnValueOut:
    """A field's or key's value; a date's ``num`` is its moment, which filters and sorts compare."""
    return ColumnValueOut(num=instant_or_none(text) if fmt in DATE_TYPES else num, text=text)


def compute_column(
    snap: _Snapshot, column_row: RowMapping, source: ColumnSource, kind: str, item_id: int
) -> ColumnValueOut:
    fmt = str(column_row["format"])
    if isinstance(source, FieldColumnSource):
        defn = snap.fields_by_key.get(source.field)
        value = _item_response_values(snap, kind, item_id).get(source.field)
        if defn is None:
            return ColumnValueOut(num=None, text=None if value is None else str(value))
        return _value(*_field_value_parts(defn, value, fmt), fmt)
    if isinstance(source, MetaColumnSource):
        value = snap.meta.get((kind, item_id), {}).get(source.meta)
        return _value(*_meta_parts(value, fmt), fmt)
    if isinstance(source, CountColumnSource):
        task = snap.tasks_by_key.get(source.task)
        if task is None:
            return ColumnValueOut()
        if task.timeline:
            count = sum(
                1
                for task_key, _item_kind, label, _values in snap.timeline.get(item_id, [])
                if task_key == source.task and (source.cls is None or label == source.cls)
            )
        else:
            count = sum(
                1
                for task_key, label, _attrs, _text in snap.annotations.get((kind, item_id), [])
                if task_key == source.task and (source.cls is None or label == source.cls)
            )
        return ColumnValueOut(num=float(count), text=str(count))
    if isinstance(source, AgreementColumnSource):
        if source.task is not None:
            score = _task_agreement(snap, source, kind, item_id)
        else:
            score = _field_agreement(snap, source, kind, item_id)
        if score is None:
            return ColumnValueOut()
        return ColumnValueOut(num=score, text=_percent(score) if fmt == "percent" else _format_number(score))
    if isinstance(source, AggregateColumnSource):
        num, text = _aggregate(snap, source, kind, item_id)
        return ColumnValueOut(num=num, text=text)
    if isinstance(source, PredictionColumnSource):
        score = _prediction_stat(snap, source, kind, item_id)
        if score is None:
            return ColumnValueOut()
        if source.stat == "count":
            return ColumnValueOut(num=score, text=str(int(score)))
        return ColumnValueOut(num=score, text=_percent(score) if fmt == "percent" else _format_number(score))
    return ColumnValueOut()


def _write_values(conn: Connection, snap: _Snapshot, kind: str, ids: Sequence[int]) -> None:
    """Replace the snapshot's columns' values for these items."""
    item = column_value.c.image_id if kind == "image" else column_value.c.video_id
    chosen = [row["id"] for row, _ in snap.columns]
    conn.execute(delete(column_value).where(among(item, ids), column_value.c.column_id.in_(chosen)))
    now = _now()
    rows = []
    for item_id in ids:
        for row, source in snap.columns:
            value = compute_column(snap, row, source, kind, item_id)
            if value.num is None and value.text is None:
                continue
            rows.append(
                {
                    "column_id": row["id"],
                    "image_id": item_id if kind == "image" else None,
                    "video_id": item_id if kind == "video" else None,
                    "num": value.num,
                    "text": value.text,
                    "updated_at": now,
                }
            )
    if rows:
        conn.execute(insert(column_value), rows)


def _batches(kind: str, ids: Sequence[int]) -> Iterator[Sequence[int]]:
    """Enough items at a time to save queries, few enough to hold: one video may have 100,000 boxes."""
    size = 200 if kind == "image" else 1
    for start in range(0, len(ids), size):
        yield ids[start : start + size]


def _refresh_values(
    conn: Connection,
    repo: ProjectRepository,
    kind: str,
    ids: Sequence[int],
    only: Collection[int] | None = None,
) -> None:
    """Work out these items' values, or those of the columns ``only``, and store them.

    The items are locked before anything is read: two writers of one item take
    turns, so that neither stores values it worked out before the other's change.
    """
    lock_rows(conn, image.c.id if kind == "image" else video.c.id, ids)
    snap = _load_snapshot(conn, repo, kind, ids)
    if only is not None:
        snap.columns = [(row, source) for row, source in snap.columns if row["id"] in only]
    _write_values(conn, snap, kind, ids)


def materialise_items_conn(conn: Connection, repo: ProjectRepository, kind: str, ids: Sequence[int]) -> None:
    """Refresh these items' custom column values inside the caller's transaction."""
    has_columns = conn.execute(
        select(project_column.c.id).where(project_column.c.project_id == repo.project_id).limit(1)
    ).first()
    if has_columns is None:
        return
    for batch in _batches(kind, ids):
        _refresh_values(conn, repo, kind, batch)


def schedule_recompute(jobs: JobBackend | None, repo: ProjectRepository, keys: Sequence[str]) -> str | None:
    """Recompute the named columns in a background job and return its id; here and now without a runner."""
    if not keys:
        return None
    if jobs is None:
        recompute_all(repo, keys=keys)
        return None
    who = actor.current()

    def work(handle: JobHandle) -> dict[str, int]:
        with actor.acting_as(who):
            return recompute_all(repo, keys=keys, handle=handle)

    job = jobs.submit(
        "recompute_columns",
        f"columns:{repo.folder}:{uuid.uuid4().hex[:8]}",
        work,
        payload={"project": repo.folder, "keys": list(keys)},
        project=repo.folder,
    )
    return job.id


def recompute_all(
    repo: ProjectRepository, *, keys: Sequence[str] | None = None, handle: JobHandle | None = None
) -> dict[str, int]:
    """Recompute every item's value for the project's columns (or those named)."""
    with connection() as conn:
        column_rows = _columns_rows_conn(conn, repo.project_id)
        wanted = set(keys) if keys is not None else None
        chosen = {row["id"] for row in column_rows if wanted is None or row["key"] in wanted}
        if not chosen:
            return {"items": 0, "columns": 0}
    kind = "video" if repo.setup_type.media == "video" else "image"
    table = video if kind == "video" else image
    with connection() as conn:
        ids = list(
            conn.execute(
                select(table.c.id).where(table.c.project_id == repo.project_id).order_by(table.c.id)
            ).scalars()
        )
    done = 0
    for batch in _batches(kind, ids):
        if handle is not None:
            handle.raise_if_cancelled()
        # atomic: SQLite would otherwise let another writer in between the reads and the first write.
        with atomic(), transaction() as conn:
            _refresh_values(conn, repo, kind, batch, only=chosen)
        done += len(batch)
        if handle is not None:
            handle.progress(
                100.0 * done / len(ids),
                f"{done} of {len(ids)} items",
                done=done,
                total=len(ids),
                items="items",
            )
    return {"items": done, "columns": len(chosen)}


def values_for_images(
    repo: ProjectRepository, image_ids: Sequence[int], keys: Sequence[str] | None = None
) -> dict[int, dict[str, ColumnValueOut]]:
    """The selected custom columns' values for a page of images, in one query."""
    if not image_ids:
        return {}
    with connection() as conn:
        rows = (
            conn.execute(
                select(project_column.c.id, project_column.c.key)
                .where(project_column.c.project_id == repo.project_id)
                .order_by(project_column.c.position)
            )
            .mappings()
            .all()
        )
        wanted = list(rows) if keys is None else [row for row in rows if row["key"] in set(keys)]
        if not wanted:
            return {}
        ids = {row["id"]: row["key"] for row in wanted}
        values = (
            conn.execute(
                select(column_value).where(
                    column_value.c.column_id.in_(list(ids)), among(column_value.c.image_id, image_ids)
                )
            )
            .mappings()
            .all()
        )
    out: dict[int, dict[str, ColumnValueOut]] = {i: {} for i in image_ids}
    for row in values:
        out.setdefault(row["image_id"], {})[ids[row["column_id"]]] = ColumnValueOut(
            num=row["num"], text=row["text"]
        )
    for i in image_ids:
        for key in ids.values():
            out[i].setdefault(key, ColumnValueOut())
    return out


def values_for_videos(
    repo: ProjectRepository, video_ids: Sequence[int], keys: Sequence[str] | None = None
) -> dict[int, dict[str, ColumnValueOut]]:
    """The selected custom columns' values for video items, in one query."""
    if not video_ids:
        return {}
    with connection() as conn:
        rows = (
            conn.execute(
                select(project_column.c.id, project_column.c.key)
                .where(project_column.c.project_id == repo.project_id)
                .order_by(project_column.c.position)
            )
            .mappings()
            .all()
        )
        wanted = list(rows) if keys is None else [row for row in rows if row["key"] in set(keys)]
        if not wanted:
            return {}
        ids = {row["id"]: row["key"] for row in wanted}
        values = (
            conn.execute(
                select(column_value).where(
                    column_value.c.column_id.in_(list(ids)), among(column_value.c.video_id, video_ids)
                )
            )
            .mappings()
            .all()
        )
    out: dict[int, dict[str, ColumnValueOut]] = {i: {} for i in video_ids}
    for row in values:
        out.setdefault(row["video_id"], {})[ids[row["column_id"]]] = ColumnValueOut(
            num=row["num"], text=row["text"]
        )
    for i in video_ids:
        for key in ids.values():
            out[i].setdefault(key, ColumnValueOut())
    return out


def sync_columns_conn(conn: Connection, project_id: int, doc: Any) -> list[str]:
    """Make ``project_column`` match the schema document's ``columns``.

    Returns the keys whose values must be recomputed (new, or source/format changed).
    """
    rows = _columns_rows_conn(conn, project_id)
    by_key = {row["key"]: row for row in rows}
    wanted = {column.key for column in doc.columns}
    for row in rows:
        if row["key"] not in wanted:
            conn.execute(delete(project_column).where(project_column.c.id == row["id"]))
    recompute: list[str] = []
    now = _now()
    for position, column in enumerate(doc.columns):
        fmt = doc.resolve_format(column)
        source_json = _dump_source(column.source)
        existing = by_key.get(column.key)
        if existing is None:
            conn.execute(
                insert(project_column).values(
                    project_id=project_id,
                    key=column.key,
                    name=column.name,
                    source=source_json,
                    format=fmt,
                    position=position,
                    sortable=column.sortable,
                    filterable=column.filterable,
                    show_in_grid=column.show_in_grid,
                    show_in_editor=column.show_in_editor,
                    created_at=now,
                )
            )
            recompute.append(column.key)
            continue
        changed_definition = existing["source"] != source_json or existing["format"] != fmt
        values = {
            "name": column.name,
            "source": source_json,
            "format": fmt,
            "position": position,
            "sortable": column.sortable,
            "filterable": column.filterable,
            "show_in_grid": column.show_in_grid,
            "show_in_editor": column.show_in_editor,
        }
        if (
            any(
                values[field_name] != existing[field_name]
                for field_name in (
                    "name",
                    "format",
                    "position",
                    "sortable",
                    "filterable",
                    "show_in_grid",
                    "show_in_editor",
                )
            )
            or changed_definition
        ):
            values["updated_at"] = now
            conn.execute(update(project_column).where(project_column.c.id == existing["id"]).values(**values))
        if changed_definition:
            recompute.append(column.key)
    return recompute


__all__ = [
    "create_column",
    "delete_column",
    "list_columns",
    "materialise_items_conn",
    "recompute_all",
    "slug_key",
    "sync_columns_conn",
    "update_column",
    "values_for_images",
    "values_for_videos",
]
