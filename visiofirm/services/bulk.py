"""Bulk actions on selected images or on every image matching a filter.

Every action runs as a background job (the W2 tray card follows it, with
counts and progress), so a project of 100k images never blocks a request. The
target is either the selected filenames or the same structured filter tree the
image browser uses.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from sqlalchemy import select, update

from visiofirm import events
from visiofirm.actor import Actor, acting_as
from visiofirm.db.engine import after_commit, among, atomic, connection, lock_rows, transaction
from visiofirm.db.repository import ImageFilter, ProjectRepository
from visiofirm.db.tables import (
    _now,
    annotation_flag,
    image,
    item_response,
)
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.fields import AttributeDef, clean_value, dump_values, load_values
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schema.service import build_document
from visiofirm.schemas import BulkRequest
from visiofirm.services import image_deletion, kept_exports, workflow
from visiofirm.services.jobs import JobHandle

CHUNK = 200
SPLIT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,15}$")


def resolve_targets(repo: ProjectRepository, body: BulkRequest, user_id: int | None = None) -> list[int]:
    """The image ids the action applies to: the selected files, or the filter's matches."""
    if body.images is not None:
        named = repo.image_ids_named(body.images)
        missing = [name for name in body.images if name not in named]
        if missing:
            raise NotFound("Images not found in project", images=missing[:20], missing=len(missing))
        return list(dict.fromkeys(named[name] for name in body.images))
    queue_scope = None
    if body.queue is not None:
        if user_id is None:
            raise ValidationFailed("A queue filter needs the signed-in person")
        queue_scope = workflow.scope(workflow.settings(repo), user_id, body.queue)
    return repo.image_ids(ImageFilter(rules=body.filter, queue=queue_scope))


def _report(handle: JobHandle, processed: int, total: int, detail: str = "") -> None:
    percent = 100.0 * processed / total if total else 100.0
    handle.progress(
        min(100.0, percent),
        detail or f"{processed}/{total} images",
        done=processed,
        total=total,
        items="images",
    )


def _in_batches(
    ids: list[int],
    handle: JobHandle,
    change: Callable[[list[int]], int],
    announce: Callable[[int], object] | None = None,
) -> int:
    """Apply ``change`` to the images a batch at a time; returns how many it says it changed.

    Each batch is stored whole or not at all. Cancelled, or failing part way,
    the job keeps the batches already done, its last progress says how many
    images that is, and ``announce`` is told, as it is after a full run.
    """
    changed = 0
    _report(handle, 0, len(ids))
    try:
        for start in range(0, len(ids), CHUNK):
            handle.raise_if_cancelled()
            batch = ids[start : start + CHUNK]
            with atomic():
                with connection() as conn:
                    lock_rows(conn, image.c.id, batch)
                done = change(batch)
            changed += done  # only now is it stored
            _report(handle, start + len(batch), len(ids))
    finally:
        if announce is not None and changed:
            announce(changed)
    return changed


def _tag_definitions(repo: ProjectRepository, body: BulkRequest) -> tuple[ProjectSchemaDocument, str]:
    doc = build_document(repo)
    fields = {defn.key: defn for defn in doc.fields}
    if body.field:
        defn = fields.get(body.field)
        if defn is None:
            raise ValidationFailed("Unknown item field", field=body.field, known=sorted(fields))
    else:
        tag_fields = [defn for defn in doc.fields if (defn.group or "").lower() == "tags"]
        tag_fields = tag_fields or [defn for defn in doc.fields if defn.key in ("tags", "tag")]
        if not tag_fields:
            raise ValidationFailed(
                "This project has no tag fields: add a choice or multi field in the group Tags"
            )
        defn = tag_fields[0]
    if defn.type not in ("choice", "select", "multi"):
        raise ValidationFailed("Tags are choice or multi item fields", field=defn.key, type=defn.type)
    return doc, defn.key


def _tag_value(
    defn_key: str,
    defn: AttributeDef,
    current: Any,
    raw: Any,
    mode: str,
) -> Any:
    """The field value after adding/removing/setting the tag, validated against the field."""
    if mode == "remove":
        if raw is None:
            return None
        wanted = raw if isinstance(raw, list) else [raw]
        if defn.type == "multi":
            existing = list(current) if isinstance(current, list) else []
            rest = [item for item in existing if item not in wanted]
            return clean_value(defn, rest) if rest else None
        return None if current in wanted else current
    values = raw if isinstance(raw, list) else [raw]
    if not values:
        raise ValidationFailed("tag needs a value", field=defn_key)
    if defn.type == "multi":
        existing = list(current) if isinstance(current, list) else []
        if mode == "set":
            merged = values
        else:
            merged = [*existing, *values]
        return clean_value(defn, merged)
    chosen = values[0]
    return clean_value(defn, chosen)


def _run_tag(
    repo: ProjectRepository, body: BulkRequest, ids: list[int], handle: JobHandle, origin: str
) -> dict[str, Any]:
    doc, field_key = _tag_definitions(repo, body)
    defn = next(defn for defn in doc.fields if defn.key == field_key)
    # Validate the tag value up front, before touching any item.
    _tag_value(field_key, defn, [] if defn.type == "multi" else None, body.value, body.mode)
    from visiofirm.services import columns as columns_service
    from visiofirm.services.responses import response_etag

    def change(chunk: list[int]) -> int:
        with transaction() as conn:
            rows = (
                conn.execute(
                    select(
                        item_response.c.id,
                        item_response.c.image_id,
                        item_response.c["values"],
                        item_response.c.schema_version,
                    ).where(item_response.c.image_id.in_(chunk), item_response.c.set_id == 0)
                )
                .mappings()
                .all()
            )
            existing = {int(r["image_id"]): r for r in rows}
            now = _now()
            for image_id in chunk:
                row = existing.get(image_id)
                current = load_values(row["values"]) if row is not None else {}
                new_value = _tag_value(field_key, defn, current.get(field_key), body.value, body.mode)
                values = dict(current)
                if new_value is None or new_value == [] or new_value == "":
                    values.pop(field_key, None)
                else:
                    values[field_key] = new_value
                values_json = dump_values(values) or "{}"
                schema_version = doc.version
                etag = response_etag(values, [], [], schema_version)
                if row is not None:
                    conn.execute(
                        update(item_response)
                        .where(item_response.c.id == row["id"])
                        .values(
                            values=values_json,
                            schema_version=schema_version,
                            etag=etag,
                            updated_at=now,
                        )
                    )
                else:
                    conn.execute(
                        item_response.insert().values(
                            image_id=image_id,
                            set_id=0,
                            values=values_json,
                            schema_version=doc.version,
                            origin=origin or "human",
                            etag=etag,
                            created_at=now,
                        )
                    )
            columns_service.materialise_items_conn(conn, repo, "image", chunk)
            conn.execute(
                update(image)
                .where(image.c.id.in_(chunk), image.c.project_id == repo.project_id)
                .values(updated_at=now)
            )
        return len(chunk)

    def announce(count: int) -> None:
        events.emit(
            "images.tagged",
            project_id=repo.project_id,
            count=count,
            field=field_key,
            value=body.value,
            mode=body.mode,
        )

    return {"updated": _in_batches(ids, handle, change, announce), "field": field_key}


def _run_assign(
    repo: ProjectRepository, body: BulkRequest, ids: list[int], handle: JobHandle, user_id: int
) -> dict[str, Any]:
    total = len(ids)
    _report(handle, 0, total, f"Assigning {total} images")
    if not ids:
        return {"images": 0, "tasks": 0}
    result = workflow.assign_ids(
        repo, user_id, ids, to=list(body.to), kind=body.kind, split=body.split_evenly
    )
    _report(handle, total, total)
    return {"images": result.images, "tasks": result.tasks}


def _run_status(
    repo: ProjectRepository, body: BulkRequest, ids: list[int], handle: JobHandle
) -> dict[str, Any]:
    stage = body.stage
    assert stage is not None

    def change(chunk: list[int]) -> int:
        with transaction() as conn:
            conn.execute(
                update(image)
                .where(image.c.id.in_(chunk), image.c.project_id == repo.project_id)
                .values(stage=stage, updated_at=_now())
            )
        return len(chunk)

    def announce(count: int) -> None:
        events.emit("images.status", project_id=repo.project_id, count=count, stage=stage)

    return {"updated": _in_batches(ids, handle, change, announce), "stage": stage}


def _run_predictions(
    repo: ProjectRepository, body: BulkRequest, ids: list[int], handle: JobHandle, *, accept: bool
) -> dict[str, Any]:
    from visiofirm.services import annotating

    scope: dict[str, Any] = {
        "min_confidence": body.min_confidence,
        "origin": body.origin,
        "labels": body.classes,
    }
    if accept:
        return {
            "accepted": _in_batches(
                ids, handle, lambda chunk: annotating.accept(repo, image_ids=chunk, **scope)["accepted"]
            )
        }
    return {
        "deleted": _in_batches(
            ids, handle, lambda chunk: annotating.discard(repo, image_ids=chunk, **scope)["deleted"]
        )
    }


def _run_split(
    repo: ProjectRepository, body: BulkRequest, ids: list[int], handle: JobHandle
) -> dict[str, Any]:
    raw = body.split or ""
    split = raw.strip()
    if split and not SPLIT_NAME.fullmatch(split):
        raise ValidationFailed("A split name is letters, digits, _ or - (at most 16)", split=raw)
    value = split or None

    def change(chunk: list[int]) -> int:
        with transaction() as conn:
            conn.execute(
                update(image)
                .where(image.c.id.in_(chunk), image.c.project_id == repo.project_id)
                .values(split=value)
            )
        return len(chunk)

    def announce(count: int) -> None:
        events.emit("images.split", project_id=repo.project_id, count=count, split=value)

    return {"updated": _in_batches(ids, handle, change, announce), "split": value}


def _run_flag(
    repo: ProjectRepository, body: BulkRequest, ids: list[int], handle: JobHandle, origin: str, user_id: int
) -> dict[str, Any]:
    reason = body.reason.strip() or "Flagged in bulk"

    def change(chunk: list[int]) -> int:
        with transaction() as conn:
            conn.execute(
                annotation_flag.insert(),
                [
                    {
                        "project_id": repo.project_id,
                        "image_id": image_id,
                        "reason": reason,
                        "origin": origin,
                        "created_by": user_id,
                        "created_at": _now(),
                    }
                    for image_id in chunk
                ],
            )
        return len(chunk)

    def announce(count: int) -> None:
        events.emit("images.flagged", project_id=repo.project_id, count=count, reason=reason)

    return {"flagged": _in_batches(ids, handle, change, announce)}


def _run_delete(repo: ProjectRepository, ids: list[int], handle: JobHandle) -> dict[str, Any]:
    names: list[str] = []

    def change(chunk: list[int]) -> int:
        removed = image_deletion.delete_images(repo, chunk)
        after_commit(lambda: names.extend(removed[: 100 - len(names)]))
        return len(removed)

    def announce(count: int) -> None:
        events.emit("images.deleted", project_id=repo.project_id, count=count, images=names)

    return {"deleted": _in_batches(ids, handle, change, announce)}


def _run_export(
    repo: ProjectRepository, body: BulkRequest, ids: list[int], handle: JobHandle
) -> dict[str, Any]:
    from visiofirm.exporter import VFExporter
    from visiofirm.services import versioning

    if not ids:
        raise ValidationFailed("No images match the selection")
    with connection() as conn:
        paths = list(
            conn.execute(
                select(image.c.path)
                .where(among(image.c.id, ids), image.c.project_id == repo.project_id)
                .order_by(image.c.id)
            ).scalars()
        )
    if not paths:
        raise ValidationFailed("No images match the selection")
    total = len(paths)
    _report(handle, 0, total, "Building the export")
    handle.raise_if_cancelled()
    source = versioning.snapshot(repo, body.ref) if body.ref and body.ref != "main" else repo
    split_choices = body.split_choices or ["train"]
    split_ratios = body.split_ratios or {"train": 100}

    def build(folder: Path) -> Path:
        exporter = VFExporter(
            project=source,
            path=str(folder),
            format=body.format.upper() if body.format else None,
            tasks={key: value.upper() for key, value in body.tasks.items()} if body.tasks else None,
            selected_images=paths or None,
            split_choices=split_choices,
            split_ratios=split_ratios,  # type: ignore[arg-type]
            extract_frames=body.extract_frames,
            semantic=body.semantic,
        )
        return Path(exporter.export())

    kept = kept_exports.keep(repo, build)
    _report(handle, total, total, f"Exported {kept.archive.name}")
    return {
        "token": kept.token,
        "filename": kept.archive.name,
        "url": kept.url,
        "images": len(paths),
    }


def run_bulk(
    repo: ProjectRepository,
    body: BulkRequest,
    *,
    user_id: int,
    actor: Actor | None = None,
    handle: JobHandle,
) -> dict[str, Any]:
    """Execute one bulk action against its resolution of matching images."""
    who = actor or Actor(user_id=user_id, kind="human", channel="web")
    with acting_as(who):
        ids = resolve_targets(repo, body, user_id)
        if body.action == "assign":
            return _run_assign(repo, body, ids, handle, user_id)
        if body.action == "status":
            return _run_status(repo, body, ids, handle)
        if body.action == "accept_predictions":
            return _run_predictions(repo, body, ids, handle, accept=True)
        if body.action == "discard_predictions":
            return _run_predictions(repo, body, ids, handle, accept=False)
        if body.action == "split":
            return _run_split(repo, body, ids, handle)
        if body.action == "tag":
            return _run_tag(repo, body, ids, handle, who.origin)
        if body.action == "flag":
            return _run_flag(repo, body, ids, handle, who.origin, user_id)
        if body.action == "delete":
            return _run_delete(repo, ids, handle)
        if body.action == "export":
            return _run_export(repo, body, ids, handle)
        raise ValidationFailed("Unknown bulk action", action=body.action)


def run_bulk_payload(handle: JobHandle, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Rebuild a bulk job from its plain-data payload (distributable workers)."""
    from visiofirm.api.deps import project_root

    repo = ProjectRepository.open(project_root(str(payload["project"])))
    body = BulkRequest.model_validate(payload["request"])
    actor = (
        Actor(
            user_id=int(payload["user_id"]),
            kind=str(payload.get("actor_kind", "human")),
            channel=payload.get("channel", "web"),
            session_id=payload.get("session_id"),
        )
        if payload.get("user_id") is not None
        else None
    )
    return run_bulk(repo, body, user_id=int(payload.get("user_id") or 0), actor=actor, handle=handle)


__all__ = ["resolve_targets", "run_bulk", "run_bulk_payload"]
