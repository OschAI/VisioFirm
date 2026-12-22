"""Item responses: item fields, video timeline events/segments, metadata and validation.

One JSON row per item and annotation set (``item_response``, ``set_id`` 0 is
the final answer) and one row per timeline event/segment (``timeline_item``).
Writes validate values against the project schema's item fields and each
label class's attributes, enforce the ETag, and refresh the item's custom
column values in the same transaction.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import JsonValue
from sqlalchemy import Connection, delete, insert, select, update

from visiofirm import events as event_bus
from visiofirm.actor import current as current_actor
from visiofirm.db.engine import connection, lock_rows, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import (
    _now,
    image,
    item_response,
    project_task,
    timeline_item,
    video,
)
from visiofirm.errors import AuthorizationFailed, NotFound, PreconditionFailed, ValidationFailed
from visiofirm.fields import (
    AttributeDef,
    clean_value,
    dump_values,
    is_missing,
    json_fault,
    load_values,
)
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schema.service import build_document
from visiofirm.schema.store import dump_meta, load_meta
from visiofirm.schemas import (
    ItemMetaOut,
    ItemMetaPatch,
    ItemResponseOut,
    ItemResponseSave,
    ItemsMetaIn,
    MetaApplied,
    ResponseValidation,
    TimelineItemIn,
    TimelineItemOut,
    ValidationIssue,
)

ItemKind = Literal["image", "video"]


def _item_kind(repo: ProjectRepository) -> ItemKind:
    return "video" if repo.setup_type.media == "video" else "image"


def item_ref(repo: ProjectRepository, item_id: int) -> tuple[ItemKind, int, str, dict[str, JsonValue], float]:
    """Resolve the project's item id (video id on video projects, image id otherwise)."""
    kind = _item_kind(repo)
    if kind == "video":
        record = repo.require_video(item_id)
        with connection() as conn:
            meta_raw, fps = conn.execute(select(video.c.meta, video.c.fps).where(video.c.id == item_id)).one()
        return kind, item_id, record.name, load_meta(meta_raw), float(fps or 0.0)
    record = repo.require_image_by_id(item_id)
    with connection() as conn:
        meta_raw = conn.execute(select(image.c.meta).where(image.c.id == item_id)).scalar_one()
    return kind, item_id, Path(record.path).name, load_meta(meta_raw), 0.0


def _check_set(
    repo: ProjectRepository,
    item_kind: ItemKind,
    item_id: int,
    set_id: int,
    *,
    user_id: int | None = None,
    write: bool = False,
) -> None:
    if set_id == 0:
        return
    if item_kind != "image":
        raise ValidationFailed("Video responses have one answer per video (set=final)", set_id=set_id)
    record = repo.annotation_set(set_id)
    if record.image_id != item_id:
        raise NotFound("Annotation set not found for this item", set_id=set_id)
    if user_id is None:
        return
    if write and record.owner_id != user_id:
        raise AuthorizationFailed("Only its annotator can change an annotation set", set_id=set_id)
    if not write:
        from visiofirm.services import annotation_sets

        listed = next(
            (s for s in annotation_sets.list_sets(repo, item_id, user_id).sets if s.id == set_id),
            None,
        )
        if listed is None or listed.hidden:
            raise NotFound("Annotation set not found for this item", set_id=set_id)


def _timeline_rows(
    conn: Connection, video_id: int, task_ids: dict[int, tuple[str, str]]
) -> list[dict[str, Any]]:
    rows = (
        conn.execute(
            select(timeline_item)
            .where(timeline_item.c.video_id == video_id)
            .order_by(timeline_item.c.frame, timeline_item.c.id)
        )
        .mappings()
        .all()
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        task = task_ids.get(row["task_id"])
        out.append(
            {
                "id": row["id"],
                "task": task[0] if task else str(row["task_id"]),
                "kind": row["kind"],
                "label": row["label"],
                "frame": row["frame"],
                "end_frame": row["end_frame"],
                "values": load_values(row["values"]),
                "schema_version": row["schema_version"],
                "origin": row["origin"],
                "confidence": row["confidence"],
                "run_id": row["run_id"],
            }
        )
    return out


def _timeline_out(item: dict[str, Any], fps: float) -> TimelineItemOut:
    rate = fps if fps > 0 else 0.0
    frame = int(item["frame"])
    end = item.get("end_frame")
    return TimelineItemOut(
        id=int(item.get("id") or 0),
        task=str(item["task"]),
        kind="segment" if item["kind"] == "segment" else "event",
        label=str(item["label"]),
        frame=frame,
        end_frame=end,
        seconds=round(frame / rate, 3) if rate else 0.0,
        end_seconds=round(end / rate, 3) if rate and end is not None else None,
        values=dict(item.get("values") or {}),
        schema_version=int(item.get("schema_version") or 1),
        origin=item.get("origin"),
        confidence=item.get("confidence"),
        run_id=item.get("run_id"),
    )


def response_etag(
    values: Mapping[str, JsonValue],
    events: Sequence[Mapping[str, Any]],
    segments: Sequence[Mapping[str, Any]],
    schema_version: int,
) -> str:
    material = {
        "values": dict(sorted(values.items())),
        "schema_version": schema_version,
        "events": [
            {k: item.get(k) for k in ("task", "label", "frame", "values", "confidence")} for item in events
        ],
        "segments": [
            {k: item.get(k) for k in ("task", "label", "frame", "end_frame", "values", "confidence")}
            for item in segments
        ],
    }
    digest = hashlib.sha1(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()[:20]
    return f'"{digest}"'


def _check_etag(current: str, if_match: str | None) -> None:
    if not if_match or if_match.strip() == "*":
        return
    wanted = {token.strip() for token in if_match.split(",")}
    if current not in wanted and current.strip('"') not in {token.strip('"') for token in wanted}:
        raise PreconditionFailed(
            "This response changed since you read it; reload and try again", current_etag=current
        )


def _task_maps(conn: Connection, project_id: int) -> tuple[dict[int, tuple[str, str]], dict[str, Any]]:
    rows = (
        conn.execute(
            select(project_task)
            .where(project_task.c.project_id == project_id)
            .order_by(project_task.c.position, project_task.c.id)
        )
        .mappings()
        .all()
    )
    by_id = {int(row["id"]): (row["key"], row["type_key"]) for row in rows}
    by_key = {row["key"]: row for row in rows if row["archived_at"] is None}
    return by_id, by_key


def _doc_tasks(doc: ProjectSchemaDocument) -> dict[str, Any]:
    return {task.key: task for task in doc.tasks}


def _class_attributes(doc: ProjectSchemaDocument, task_key: str, label: str) -> list[AttributeDef] | None:
    task = _doc_tasks(doc).get(task_key)
    if task is None:
        return None
    cls = next((c for c in task.classes if c.name == label), None)
    return cls.attributes if cls is not None else None


def _validate_values(
    doc: ProjectSchemaDocument,
    raw: Mapping[str, JsonValue],
    meta: Mapping[str, JsonValue],
) -> tuple[dict[str, JsonValue], list[ValidationIssue]]:
    issues: list[ValidationIssue] = []
    by_key = {defn.key: defn for defn in doc.fields}
    cleaned: dict[str, JsonValue] = {}
    for key, value in raw.items():
        defn = by_key.get(key)
        if defn is None:
            issues.append(
                ValidationIssue(
                    severity="blocking",
                    code="unknown_field",
                    message=f"Unknown item field '{key}'",
                    field=key,
                )
            )
            continue
        if value is None:
            continue
        if (
            isinstance(value, str)
            and value == ""
            and defn.type
            in (
                "select",
                "choice",
                "text",
                "date",
                "datetime",
            )
        ):
            continue
        if isinstance(value, (list, tuple)) and not value and defn.type == "multi":
            continue
        try:
            cleaned[key] = clean_value(defn, value)
        except ValueError as exc:
            issues.append(
                ValidationIssue(
                    severity="blocking",
                    code="invalid_value",
                    message=f"{key}: {exc}",
                    field=key,
                )
            )
    # Defaults and default_from meta for missing values; hidden (show_if) fields
    # get neither defaults nor required checks.
    for defn in doc.fields:
        if defn.show_if is not None and not defn.show_if.matches(cleaned.get(defn.show_if.field)):
            continue
        if defn.key not in cleaned:
            if defn.default is not None:
                try:
                    cleaned[defn.key] = clean_value(defn, defn.default)
                except ValueError:
                    pass
            elif defn.default_from is not None:
                source = defn.default_from[len("meta.") :]
                if source in meta and meta[source] is not None:
                    try:
                        cleaned[defn.key] = clean_value(defn, meta[source])
                    except ValueError:
                        pass
        if defn.required and is_missing(defn, cleaned.get(defn.key)):
            issues.append(
                ValidationIssue(
                    severity="blocking",
                    code="required",
                    message=f"{defn.key} is required",
                    field=defn.key,
                )
            )
    return cleaned, issues


def _validate_timeline(
    doc: ProjectSchemaDocument,
    events: Sequence[TimelineItemIn],
    segments: Sequence[TimelineItemIn],
    item_kind: ItemKind,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[ValidationIssue]]:
    issues: list[ValidationIssue] = []
    if item_kind != "video":
        if events or segments:
            issues.append(
                ValidationIssue(
                    severity="blocking",
                    code="timeline_on_image",
                    message="Events and segments are only for video items",
                )
            )
        return [], [], issues
    tasks = _doc_tasks(doc)
    event_tasks = [key for key, task in tasks.items() if task.type == "event"]
    segment_tasks = [key for key, task in tasks.items() if task.type == "segment"]

    def normalize(
        items: Sequence[TimelineItemIn], expected: str, allowed_tasks: list[str]
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for raw in items:
            task_key = raw.task
            if task_key is None:
                matching = [
                    key for key in allowed_tasks if any(cls.name == raw.label for cls in tasks[key].classes)
                ]
                if len(matching) == 1:
                    task_key = matching[0]
                elif len(allowed_tasks) == 1:
                    task_key = allowed_tasks[0]
                else:
                    issues.append(
                        ValidationIssue(
                            severity="blocking",
                            code="missing_task",
                            message=f"Name the {expected} task for '{raw.label}'",
                            task=None,
                            label=raw.label,
                        )
                    )
                    continue
            task = tasks.get(task_key)
            if task is None:
                issues.append(
                    ValidationIssue(
                        severity="blocking",
                        code="unknown_task",
                        message=f"Unknown task '{task_key}'",
                        task=task_key,
                        label=raw.label,
                    )
                )
                continue
            if task.type != expected:
                issues.append(
                    ValidationIssue(
                        severity="blocking",
                        code="wrong_task_type",
                        message=f"Task '{task_key}' is a {task.type} task, not {expected}",
                        task=task_key,
                        label=raw.label,
                    )
                )
                continue
            attrs = _class_attributes(doc, task_key, raw.label)
            if attrs is None:
                issues.append(
                    ValidationIssue(
                        severity="blocking",
                        code="unknown_label",
                        message=f"Task '{task_key}' has no class '{raw.label}'",
                        task=task_key,
                        label=raw.label,
                    )
                )
                continue
            if expected == "segment":
                if raw.end_frame is None or raw.end_frame <= raw.frame:
                    issues.append(
                        ValidationIssue(
                            severity="blocking",
                            code="invalid_span",
                            message="A segment needs an end_frame greater than frame",
                            task=task_key,
                            label=raw.label,
                        )
                    )
                    continue
            values, value_issues = _validate_values_with(attrs, raw.values)
            for issue in value_issues:
                issue.task = task_key
                issue.label = raw.label
            issues.extend(value_issues)
            out.append(
                {
                    "task": task_key,
                    "kind": expected,
                    "label": raw.label,
                    "frame": raw.frame,
                    "end_frame": raw.end_frame if expected == "segment" else None,
                    "values": values,
                    "origin": raw.origin,
                    "confidence": raw.confidence,
                }
            )
        return out

    normalized_events = normalize(events, "event", event_tasks)
    normalized_segments = normalize(segments, "segment", segment_tasks)
    return normalized_events, normalized_segments, issues


def _validate_values_with(
    defs: Sequence[AttributeDef], raw: Mapping[str, JsonValue]
) -> tuple[dict[str, JsonValue], list[ValidationIssue]]:
    issues: list[ValidationIssue] = []
    by_key = {defn.key: defn for defn in defs}
    cleaned: dict[str, JsonValue] = {}
    for key, value in raw.items():
        defn = by_key.get(key)
        if defn is None:
            issues.append(
                ValidationIssue(
                    severity="blocking",
                    code="unknown_attribute",
                    message=f"Unknown attribute '{key}'",
                    field=key,
                )
            )
            continue
        if value is None:
            continue
        if (
            isinstance(value, str)
            and value == ""
            and defn.type
            in (
                "select",
                "choice",
                "text",
                "date",
                "datetime",
            )
        ):
            continue
        if isinstance(value, (list, tuple)) and not value and defn.type == "multi":
            continue
        try:
            cleaned[key] = clean_value(defn, value)
        except ValueError as exc:
            issues.append(
                ValidationIssue(
                    severity="blocking",
                    code="invalid_value",
                    message=f"{key}: {exc}",
                    field=key,
                )
            )
    for defn in defs:
        if defn.show_if is not None and not defn.show_if.matches(cleaned.get(defn.show_if.field)):
            continue
        if defn.key not in cleaned and defn.default is not None:
            try:
                cleaned[defn.key] = clean_value(defn, defn.default)
            except ValueError:
                pass
        if defn.required and is_missing(defn, cleaned.get(defn.key)):
            issues.append(
                ValidationIssue(
                    severity="blocking",
                    code="required",
                    message=f"{defn.key} is required",
                    field=defn.key,
                )
            )
    return cleaned, issues


def _derive_issues(
    doc: ProjectSchemaDocument,
    values: Mapping[str, JsonValue],
    events: Sequence[Mapping[str, Any]],
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for defn in doc.fields:
        if defn.derive is None:
            continue
        actual = sum(1 for event in events if event.get("task") == defn.derive.task)
        raw = values.get(defn.key)
        if raw is None:
            continue
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and int(raw) != actual:
            severity = "blocking" if defn.derive.mode == "must_match" else "warning"
            issues.append(
                ValidationIssue(
                    severity=severity,
                    code="count_mismatch",
                    message=(
                        f"{defn.key} is {int(raw)} but the event task '{defn.derive.task}' has {actual} event(s)"
                    ),
                    field=defn.key,
                    task=defn.derive.task,
                )
            )
    return issues


def _evaluate(
    doc: ProjectSchemaDocument,
    item_kind: ItemKind,
    meta: Mapping[str, JsonValue],
    body: ItemResponseSave,
) -> tuple[dict[str, JsonValue], list[dict[str, Any]], list[dict[str, Any]], list[ValidationIssue]]:
    values, issues = _validate_values(doc, body.values, meta)
    events, segments, timeline_issues = _validate_timeline(doc, body.events, body.segments, item_kind)
    issues.extend(timeline_issues)
    issues.extend(_derive_issues(doc, values, events))
    return values, events, segments, issues


def validate_response(
    repo: ProjectRepository,
    item_id: int,
    body: ItemResponseSave,
    *,
    set_id: int = 0,
    user_id: int | None = None,
) -> ResponseValidation:
    kind, item_id, _name, meta, _fps = item_ref(repo, item_id)
    _check_set(repo, kind, item_id, set_id, user_id=user_id)
    doc = build_document(repo)
    _values, _events, _segments, issues = _evaluate(doc, kind, meta, body)
    return ResponseValidation(
        valid=not any(issue.severity == "blocking" for issue in issues),
        schema_version=doc.version,
        issues=issues,
    )


def _load_response_row(conn: Connection, kind: ItemKind, item_id: int, set_id: int) -> Any:
    condition = (
        (item_response.c.image_id == item_id) if kind == "image" else (item_response.c.video_id == item_id)
    )
    return (
        conn.execute(select(item_response).where(condition, item_response.c.set_id == set_id))
        .mappings()
        .first()
    )


def _out_response(
    repo: ProjectRepository,
    kind: ItemKind,
    item_id: int,
    set_id: int,
    doc: ProjectSchemaDocument,
    fps: float,
    meta: Mapping[str, JsonValue],
    *,
    conn: Connection | None = None,
    draft: bool = False,
) -> ItemResponseOut:
    own = conn is None

    def load(link: Connection) -> tuple[Any, list[dict[str, Any]]]:
        row = _load_response_row(link, kind, item_id, set_id)
        task_by_id, task_by_key = _task_maps(link, repo.project_id)
        timeline = (
            [item for item in _timeline_rows(link, item_id, task_by_id) if item["task"] in task_by_key]
            if kind == "video"
            else []
        )
        return row, timeline

    if own:
        with connection() as link:
            row, timeline = load(link)
    else:
        assert conn is not None
        row, timeline = load(conn)
    values = load_values(row["values"]) if row else {}
    events_raw = [item for item in timeline if item["kind"] == "event"]
    segments_raw = [item for item in timeline if item["kind"] == "segment"]
    schema_version = int(row["schema_version"]) if row else doc.version
    etag = response_etag(values, events_raw, segments_raw, schema_version)

    def timeline_in(item: Mapping[str, Any], *, segment: bool) -> TimelineItemIn:
        payload = {
            k: item.get(k)
            for k in ("task", "label", "frame", "values", "confidence", "origin")
            if item.get(k) is not None
        }
        if segment:
            payload["end_frame"] = item.get("end_frame")
        return TimelineItemIn.model_validate(payload)

    body = ItemResponseSave(
        values=values,
        events=[timeline_in(item, segment=False) for item in events_raw],
        segments=[timeline_in(item, segment=True) for item in segments_raw],
        schema_version=schema_version,
    )
    _v, _e, _s, issues = _evaluate(doc, kind, meta, body)
    if draft:
        for issue in issues:
            if issue.severity == "blocking" and issue.code in ("required", "count_mismatch"):
                issue.severity = "warning"
    return ItemResponseOut(
        item_id=item_id,
        kind=kind,
        set_id=set_id,
        values=values,
        fields=dict(values),
        events=[_timeline_out(item, fps) for item in events_raw],
        segments=[_timeline_out(item, fps) for item in segments_raw],
        schema_version=schema_version,
        current_schema_version=doc.version,
        etag=etag,
        origin=row["origin"] if row else None,
        confidence=row["confidence"] if row else None,
        run_id=row["run_id"] if row else None,
        updated_at=row["updated_at"].isoformat() if row and row["updated_at"] else None,
        meta=dict(meta),
        validation=issues,
    )


def get_response(
    repo: ProjectRepository, item_id: int, *, set_id: int = 0, user_id: int | None = None
) -> ItemResponseOut:
    kind, item_id, _name, meta, fps = item_ref(repo, item_id)
    _check_set(repo, kind, item_id, set_id, user_id=user_id)
    doc = build_document(repo)
    return _out_response(repo, kind, item_id, set_id, doc, fps, meta)


def save_response(
    repo: ProjectRepository,
    item_id: int,
    body: ItemResponseSave,
    *,
    set_id: int = 0,
    if_match: str | None = None,
    draft: bool = False,
    user_id: int | None = None,
) -> ItemResponseOut:
    kind, item_id, _name, meta, fps = item_ref(repo, item_id)
    _check_set(repo, kind, item_id, set_id, user_id=user_id, write=True)
    doc = build_document(repo)
    values, events, segments, issues = _evaluate(doc, kind, meta, body)
    if draft:
        for issue in issues:
            if issue.severity == "blocking" and issue.code in ("required", "count_mismatch"):
                issue.severity = "warning"
    blocking = [issue for issue in issues if issue.severity == "blocking"]
    if blocking:
        raise ValidationFailed(
            f"Response validation failed on {blocking[0].field or blocking[0].label or 'the answer'}: {blocking[0].message}",
            issues=[issue.model_dump(mode="json") for issue in issues],
        )
    who = current_actor()
    origin = body.origin or who.origin
    from visiofirm.services import runs

    predicted_timeline = (
        [item for item in [*events, *segments] if item.get("confidence") is not None]
        if kind == "video"
        else []
    )
    if body.run_id is not None:
        runs.require_run(repo, body.run_id)
    timeline_task_id: int | None = None
    if kind == "video":
        try:
            timeline_task_id = repo.task.task_id
        except ValidationFailed:
            timeline_task_id = None
    schema_version = body.schema_version if body.schema_version is not None else doc.version
    if schema_version > doc.version:
        raise ValidationFailed(
            "The response names a schema version newer than the project's", schema_version=schema_version
        )
    etag = response_etag(values, events, segments, schema_version)
    with transaction() as conn:
        row = _load_response_row(conn, kind, item_id, set_id)
        if row is not None:
            task_by_id, task_by_key = _task_maps(conn, repo.project_id)
            existing_timeline = (
                [item for item in _timeline_rows(conn, item_id, task_by_id) if item["task"] in task_by_key]
                if kind == "video"
                else []
            )
            current = response_etag(
                load_values(row["values"]),
                [item for item in existing_timeline if item["kind"] == "event"],
                [item for item in existing_timeline if item["kind"] == "segment"],
                int(row["schema_version"]),
            )
            _check_etag(current, if_match)
        else:
            _check_etag(response_etag({}, [], [], doc.version), if_match)
        values_json = dump_values(values) or "{}"
        now = _now()
        chosen_run_id = body.run_id
        if chosen_run_id is None and predicted_timeline:
            origin_run = body.origin or who.origin
            if origin_run == "human":
                origin_run = "model:manual"
            chosen_run_id = runs.create_run_conn(
                conn,
                repo,
                kind=runs.infer_kind(origin_run, who),
                model=runs.infer_model(origin_run, who),
                parameters={"source": "timeline"},
                origin=origin_run,
                task_id=timeline_task_id,
                user_id=who.user_id,
            )
        if row is None:
            conn.execute(
                insert(item_response).values(
                    image_id=item_id if kind == "image" else None,
                    video_id=item_id if kind == "video" else None,
                    set_id=set_id,
                    values=values_json,
                    schema_version=schema_version,
                    origin=origin,
                    confidence=body.confidence,
                    run_id=chosen_run_id,
                    etag=etag,
                    created_at=now,
                )
            )
        else:
            conn.execute(
                update(item_response)
                .where(item_response.c.id == row["id"])
                .values(
                    values=values_json,
                    schema_version=schema_version,
                    origin=origin,
                    confidence=body.confidence,
                    run_id=chosen_run_id,
                    etag=etag,
                    updated_at=now,
                )
            )
        if kind == "video":
            task_by_id, task_by_key = _task_maps(conn, repo.project_id)
            live_ids = [int(task_row["id"]) for task_row in task_by_key.values()]
            old_predicted: dict[str, dict[str, int]] = {}
            for old_run_id, old_label in conn.execute(
                select(timeline_item.c.run_id, timeline_item.c.label).where(
                    timeline_item.c.video_id == item_id,
                    timeline_item.c.task_id.in_(live_ids),
                    timeline_item.c.confidence.is_not(None),
                    timeline_item.c.run_id.is_not(None),
                )
            ).all():
                counts = old_predicted.setdefault(str(old_run_id), {})
                counts[old_label] = counts.get(old_label, 0) + 1
            conn.execute(
                delete(timeline_item).where(
                    timeline_item.c.video_id == item_id, timeline_item.c.task_id.in_(live_ids)
                )
            )
            rows = []
            for item in [*events, *segments]:
                task_row = task_by_key.get(item["task"])
                if task_row is None:
                    continue
                rows.append(
                    {
                        "video_id": item_id,
                        "task_id": int(task_row["id"]),
                        "kind": item["kind"],
                        "label": item["label"],
                        "frame": item["frame"],
                        "end_frame": item["end_frame"],
                        "values": dump_values(item["values"]) or "{}",
                        "schema_version": schema_version,
                        "origin": item["origin"] or origin,
                        "confidence": item["confidence"],
                        "run_id": chosen_run_id
                        if item["confidence"] is not None or body.run_id is not None
                        else None,
                        "created_at": now,
                    }
                )
            if rows:
                conn.execute(insert(timeline_item), rows)
            new_predicted: dict[str, dict[str, int]] = {}
            if chosen_run_id is not None and predicted_timeline:
                for item in predicted_timeline:
                    counts = new_predicted.setdefault(chosen_run_id, {})
                    counts[item["label"]] = counts.get(item["label"], 0) + 1
            for affected_run in sorted(set(old_predicted) | set(new_predicted)):
                deltas: dict[str, int] = {}
                for label, count in old_predicted.get(affected_run, {}).items():
                    deltas[label] = deltas.get(label, 0) - count
                for label, count in new_predicted.get(affected_run, {}).items():
                    deltas[label] = deltas.get(label, 0) + count
                image_delta = int(affected_run in new_predicted) - int(affected_run in old_predicted)
                runs.adjust_run_counts_conn(
                    conn, repo.project_id, affected_run, labels=deltas, image_delta=image_delta
                )
        if kind == "image":
            conn.execute(update(image).where(image.c.id == item_id).values(updated_at=now))
        from visiofirm.services import columns as columns_service

        columns_service.materialise_items_conn(conn, repo, kind, [item_id])
    event_bus.emit(
        "response.updated",
        project_id=repo.project_id,
        target=str(item_id),
        item_kind=kind,
        set=set_id,
        draft=draft,
        tasks=sorted({item["task"] for item in [*events, *segments]}),
    )
    return _out_response(repo, kind, item_id, set_id, doc, fps, meta, draft=draft)


def _changed_meta(current: Mapping[str, JsonValue], changes: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """``current`` with ``changes`` made; a null value removes its key."""
    for key, value in changes.items():
        if not key or len(key) > 64:
            raise ValidationFailed("Metadata keys are 1 to 64 characters", key=key[:80])
        if value is not None and (fault := json_fault([key, value])):
            raise ValidationFailed(f"Metadata {key!r} {fault}")
    merged = {**current, **changes}
    removed = {key for key, value in changes.items() if value is None}
    return _checked_meta({key: value for key, value in merged.items() if key not in removed})


def patch_meta(
    repo: ProjectRepository,
    item_id: int,
    body: ItemMetaPatch,
) -> ItemMetaOut:
    kind, item_id, filename, current, _fps = item_ref(repo, item_id)
    meta = _changed_meta({} if body.replace else current, body.meta)
    with transaction() as conn:
        table = video if kind == "video" else image
        conn.execute(update(table).where(table.c.id == item_id).values(meta=dump_meta(meta)))
        if kind == "image":
            conn.execute(update(image).where(image.c.id == item_id).values(updated_at=_now()))
        from visiofirm.services import columns as columns_service

        columns_service.materialise_items_conn(conn, repo, kind, [item_id])
    event_bus.emit(
        "meta.updated", project_id=repo.project_id, target=str(item_id), item_kind=kind, keys=list(meta)
    )
    return ItemMetaOut(item_id=item_id, kind=kind, filename=filename, meta=meta)


def _filenames(repo: ProjectRepository) -> dict[str, tuple[ItemKind, int]]:
    with connection() as conn:
        out: dict[str, tuple[ItemKind, int]] = {}
        for row in conn.execute(
            select(image.c.id, image.c.path).where(image.c.project_id == repo.project_id)
        ).mappings():
            if "#" in row["path"]:
                continue
            out[Path(row["path"]).name] = ("image", int(row["id"]))
        for row in conn.execute(
            select(video.c.id, video.c.name).where(video.c.project_id == repo.project_id)
        ).mappings():
            out[row["name"]] = ("video", int(row["id"]))
    return out


def bulk_meta(repo: ProjectRepository, body: ItemsMetaIn) -> MetaApplied:
    lookup = _filenames(repo)
    missing: list[str] = []
    changed: defaultdict[ItemKind, set[int]] = defaultdict(set)
    updated = 0
    named = [lookup.get(Path(entry.filename).name) for entry in body.items]
    with transaction() as conn:
        from visiofirm.services import columns as columns_service

        lock_rows(conn, image.c.id, [item[1] for item in named if item is not None and item[0] == "image"])
        for entry, found in zip(body.items, named, strict=True):
            if found is None:
                missing.append(entry.filename)
                continue
            kind, item_id = found
            table = video if kind == "video" else image
            raw = conn.execute(select(table.c.meta).where(table.c.id == item_id)).scalar_one()
            current = load_meta(raw)
            meta = _changed_meta(current if body.merge else {}, entry.meta)
            conn.execute(update(table).where(table.c.id == item_id).values(meta=dump_meta(meta)))
            if kind == "image":
                conn.execute(update(image).where(image.c.id == item_id).values(updated_at=_now()))
            changed[kind].add(item_id)
            updated += 1
        for kind, ids in changed.items():
            columns_service.materialise_items_conn(conn, repo, kind, sorted(ids))
    if updated:
        event_bus.emit("meta.updated", project_id=repo.project_id, target="*", count=updated)
    return MetaApplied(updated=updated, missing=missing)


# ------------------------------------------------------- upload sidecars
META_FILENAMES = frozenset({"metadata.json", "metadata.csv", "meta.json", "meta.csv"})


def is_meta_file(path: Path) -> bool:
    name = path.name.lower()
    return name in META_FILENAMES or name.endswith(".meta.json") or name.endswith(".meta.csv")


def _csv_meta(path: Path) -> dict[str, dict[str, JsonValue]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            return {}
        name_col = next(
            (
                col
                for col in reader.fieldnames
                if col.strip().lower() in ("filename", "file", "item", "name", "image", "video")
            ),
            None,
        )
        if name_col is None:
            if path.name.lower().endswith(".meta.csv"):
                first = next(reader, None)
                base = path.name[: -len(".meta.csv")]
                meta = _checked_meta(
                    {
                        key.strip(): value.strip()
                        for key, value in (first or {}).items()
                        if key is not None and (value or "").strip() != ""
                    },
                    file=path.name,
                )
                return {base: meta} if meta else {}
            raise ValidationFailed(
                "A metadata CSV needs a filename column", file=path.name, columns=reader.fieldnames
            )
        out: dict[str, dict[str, JsonValue]] = {}
        for row in reader:
            filename = (row.get(name_col) or "").strip()
            if not filename:
                continue
            meta: dict[str, JsonValue] = {}
            for key, value in row.items():
                if key == name_col or key is None:
                    continue
                text = (value or "").strip()
                if text != "":
                    meta[key.strip()] = text
            out[filename] = _checked_meta(meta, file=path.name)
        return out


def _checked_meta(meta: Mapping[str, JsonValue], *, file: str | None = None) -> dict[str, JsonValue]:
    """Validate one item's metadata object (key lengths and key count)."""
    if len(meta) > 200:
        label = {"file": file} if file else {}
        raise ValidationFailed("At most 200 metadata keys per item", keys=len(meta), **label)
    out: dict[str, JsonValue] = {}
    for key, value in meta.items():
        if not isinstance(key, str) or not key or len(key) > 64:
            label = {"file": file} if file else {}
            raise ValidationFailed("Metadata keys are 1 to 64 characters", key=str(key)[:80], **label)
        out[key] = value
    return out


def _json_meta(path: Path) -> dict[str, dict[str, JsonValue]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationFailed("Metadata JSON could not be read", file=path.name, cause=str(exc)) from None
    lower = path.name.lower()
    if lower.endswith(".meta.json") and isinstance(raw, dict):
        # A per-item sidecar (clip.meta.json) is the metadata of one item,
        # even when a metadata value itself is an object or a list; only the
        # explicit {"items": [...]} document (with no other keys) is rows.
        wrapped_rows = set(raw) == {"items"} and isinstance(raw.get("items"), list)
        if not wrapped_rows:
            base = path.name[: -len(".meta.json")]
            return {base: _checked_meta(raw, file=path.name)}
    out: dict[str, dict[str, JsonValue]] = {}
    if isinstance(raw, dict):
        if isinstance(raw.get("items"), list):
            raw = raw["items"]
        else:
            for filename, meta in raw.items():
                if isinstance(meta, dict):
                    out[str(filename)] = _checked_meta(meta, file=path.name)
            return out
    if isinstance(raw, list):
        for row in raw:
            if not isinstance(row, dict):
                continue
            filename = None
            for key in ("filename", "file", "item", "name", "image", "video"):
                if isinstance(row.get(key), str):
                    filename = str(row[key])
                    break
            if filename is None:
                continue
            meta = {
                k: v
                for k, v in row.items()
                if k not in ("filename", "file", "item", "name", "image", "video")
            }
            out[filename] = _checked_meta(meta, file=path.name)
        return out
    raise ValidationFailed(
        "A metadata JSON file is an object of filename -> metadata or a list of rows", file=path.name
    )


def parse_metadata_file(path: Path) -> dict[str, dict[str, JsonValue]]:
    if path.suffix.lower() == ".csv":
        return _csv_meta(path)
    return _json_meta(path)


def apply_upload_metadata(repo: ProjectRepository, mapping: Mapping[str, Mapping[str, JsonValue]]) -> int:
    """Apply metadata read from upload sidecars to the project's items by filename."""
    if not mapping:
        return 0
    lookup = _filenames(repo)
    by_stem: defaultdict[str, list[tuple[ItemKind, int]]] = defaultdict(list)
    for name, item in lookup.items():
        by_stem[Path(name).stem].append(item)
    described: list[tuple[ItemKind, int, dict[str, JsonValue]]] = []
    for filename, meta in mapping.items():
        checked = _checked_meta(meta)
        bare = Path(filename).name
        matches = [lookup[bare]] if bare in lookup else by_stem.get(bare, [])
        if len(matches) == 1:
            described.append((*matches[0], checked))
    changed: defaultdict[ItemKind, set[int]] = defaultdict(set)
    with transaction() as conn:
        from visiofirm.services import columns as columns_service

        lock_rows(conn, image.c.id, [item_id for kind, item_id, _ in described if kind == "image"])
        for kind, item_id, meta in described:
            table = video if kind == "video" else image
            conn.execute(update(table).where(table.c.id == item_id).values(meta=dump_meta(meta)))
            if kind == "image":
                conn.execute(update(image).where(image.c.id == item_id).values(updated_at=_now()))
            changed[kind].add(item_id)
        for kind, ids in changed.items():
            columns_service.materialise_items_conn(conn, repo, kind, sorted(ids))
    return len(described)


def timeline_items_for_export(repo: ProjectRepository, video_id: int, fps: float) -> list[dict[str, Any]]:
    with connection() as conn:
        task_by_id, task_by_key = _task_maps(conn, repo.project_id)
        rows = [row for row in _timeline_rows(conn, video_id, task_by_id) if row["task"] in task_by_key]
    return rows


__all__ = [
    "META_FILENAMES",
    "apply_upload_metadata",
    "bulk_meta",
    "get_response",
    "is_meta_file",
    "item_ref",
    "parse_metadata_file",
    "patch_meta",
    "response_etag",
    "save_response",
    "timeline_items_for_export",
    "validate_response",
]
