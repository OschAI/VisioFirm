"""Annotation writes with provenance, concurrency control and an undo journal.

The REST routes, the MCP tools and the chat agent all write through here, so
three rules hold everywhere:

* **Provenance.** Every row records who produced it (``origin``), taken from
  the current :mod:`visiofirm.actor`.
* **Optimistic concurrency.** :func:`etag` fingerprints an image's rows; a
  write that names a stale fingerprint is refused (412) instead of silently
  overwriting a colleague or an agent.
* **Undo.** The first time an agent session touches an image, the image's full
  state is journalled, so :func:`undo_session` can put everything back.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from typing import Any

from pydantic import JsonValue
from sqlalchemy import Row, func, insert, select, update

from visiofirm import events
from visiofirm.actor import acting_as
from visiofirm.actor import current as current_actor
from visiofirm.db.engine import after_commit, atomic, connection, lock_rows, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import _now, agent_message, agent_session, annotation_flag, prediction_decision
from visiofirm.domain import Annotation, AnnotationHead, AnnotationKind
from visiofirm.errors import NotFound, PreconditionFailed, ValidationFailed
from visiofirm.fields import (
    ClassSchema,
    clean_value,
    dump_values,
    load_values,
    missing_required,
    normalize_values,
    readable_values,
    reconcile_values,
)
from visiofirm.schemas import AnnotationIn, RunKind
from visiofirm.services import annotation_sets, history, runs, semantic, workflow


# ------------------------------------------------------------------------- etags
def etag_of_rows(rows: Sequence[dict[str, Any]]) -> str:
    # Another type's geometry counts only where there is one, so a row
    # written before tasks existed keeps the fingerprint it had.
    material = [
        {
            **({"geometry": r["geometry"]} if r.get("geometry") else {}),
            **({"attributes": r["attributes"]} if r.get("attributes") else {}),
            **({"text": r["text"]} if r.get("text") is not None else {}),
            **({"reading_order": r["reading_order"]} if r.get("reading_order") is not None else {}),
            **({"text_meta": r["text_meta"]} if r.get("text_meta") else {}),
            **({"run_id": r["run_id"]} if r.get("run_id") else {}),
            **{
                k: r.get(k)
                for k in (
                    "id",
                    "label",
                    "kind",
                    "x",
                    "y",
                    "width",
                    "height",
                    "rotation",
                    "segmentation",
                    "box3d",
                    "confidence",
                    "origin",
                    "track_id",
                )
            },
        }
        for r in rows
    ]
    digest = hashlib.sha1(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()[:20]
    return f'"{digest}"'


def etag(repo: ProjectRepository, image_id: int) -> str:
    return etag_of_rows(repo.image_rows(image_id))


def check_etag(repo: ProjectRepository, image_id: int, if_match: str | None) -> None:
    if not if_match or if_match.strip() == "*":
        return
    now = etag(repo, image_id)
    wanted = {t.strip() for t in if_match.split(",")}
    if now not in wanted and now.strip('"') not in {t.strip('"') for t in wanted}:
        raise PreconditionFailed(
            "These annotations changed since you read them; reload and try again", current_etag=now
        )


# ---------------------------------------------------------------- undo journal
_JOURNALLED = re.compile(r'\{"image_id": (\d+)')


def _journalled_already(session_id: str) -> set[int]:
    """The images whose state before this session is on record; each entry starts with its image's id."""
    with connection() as conn:
        starts = conn.execute(
            select(func.substr(agent_message.c.content, 1, 40)).where(
                agent_message.c.session_id == session_id, agent_message.c.role == "journal"
            )
        ).scalars()
        return {int(found[1]) for start in starts if (found := _JOURNALLED.match(start))}


def append_entries(session_id: str, role: str, contents: Sequence[dict[str, Any]]) -> int:
    """Number and store a session's next entries; returns the last number, or 0 without any.

    One writer at a time, so no number is taken twice.
    """
    if not contents:
        return 0
    with atomic(), transaction() as conn:
        lock_rows(conn, agent_session.c.id, [session_id])
        last = conn.execute(
            select(func.coalesce(func.max(agent_message.c.seq), 0)).where(
                agent_message.c.session_id == session_id
            )
        ).scalar_one()
        conn.execute(
            insert(agent_message),
            [
                {"session_id": session_id, "seq": seq, "role": role, "content": json.dumps(content)}
                for seq, content in enumerate(contents, last + 1)
            ],
        )
    return last + len(contents)


# The images an enclosing :func:`journalled` block already records.
_recorded: ContextVar[frozenset[int]] = ContextVar("visiofirm_journalled", default=frozenset())


@contextmanager
def journalled(repo: ProjectRepository, image_ids: Iterable[int | None]) -> Iterator[None]:
    """In an agent's session, record each image before the block first changes it, and its state after.

    The state it was left in is what tells a later edit by a person. A write
    to many images opens one block for all: every save inside joins it.
    """
    ids = sorted({i for i in image_ids if i is not None} - _recorded.get())
    session_id = current_actor().session_id if current_actor().kind == "agent" else None
    if session_id is not None and ids:
        with connection() as conn:
            known = conn.execute(select(agent_session.c.id).where(agent_session.c.id == session_id)).first()
        session_id = session_id if known is not None else None
    if session_id is None or not ids:
        yield
        return
    done = _journalled_already(session_id)
    append_entries(
        session_id,
        "journal",
        [
            {
                "image_id": image_id,
                "project_id": repo.project_id,
                "reviewed": repo.is_reviewed(image_id),
                "rows": repo.image_rows(image_id),
            }
            for image_id in ids
            if image_id not in done
        ],
    )
    token = _recorded.set(_recorded.get().union(ids))
    try:
        yield
    finally:
        _recorded.reset(token)
    append_entries(
        session_id,
        "journal_after",
        [{"image_id": image_id, "etag": etag(repo, image_id)} for image_id in ids],
    )


def _accepted(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """An image's objects among its rows, without the proposals."""
    return [row for row in rows if row.get("confidence") is None]


def undo_session(
    repo: ProjectRepository, session_id: str, *, dry_run: bool = False, force: bool = False
) -> dict:
    """Restore every image an agent session changed in this project.

    Images a person edited after the agent are skipped unless ``force``,
    so undoing an agent never throws away human work silently.
    """
    with connection() as conn:
        rows = conn.execute(
            select(agent_message.c.role, agent_message.c.content)
            .where(
                agent_message.c.session_id == session_id,
                agent_message.c.role.in_(("journal", "journal_after")),
            )
            .order_by(agent_message.c.seq)
        ).all()
    before: dict[int, dict[str, Any]] = {}
    last_after: dict[int, str] = {}
    for role, content in rows:
        data = json.loads(content)
        if data.get("project_id", repo.project_id) != repo.project_id and role == "journal":
            continue
        if role == "journal":
            before.setdefault(data["image_id"], data)
        else:
            last_after[data["image_id"]] = data["etag"]
    restored, skipped, edited = [], [], []
    for image_id, data in before.items():
        try:
            repo.require_image_by_id(image_id)  # deleted since: nothing to restore
        except NotFound:
            continue
        current = etag(repo, image_id)
        if image_id in last_after and current != last_after[image_id] and not force:
            skipped.append(image_id)
            continue
        restored.append(image_id)
        if not dry_run:
            if _accepted(data["rows"]) != _accepted(repo.image_rows(image_id)):
                edited.append(image_id)
            rows = [
                row | {"attributes": dump_values(readable_values(load_values(row.get("attributes"))))}
                for row in data["rows"]
            ]
            repo.restore_image_rows(image_id, rows)
            repo.set_reviewed(image_id, None, data.get("reviewed", False))
    if not dry_run:
        history.record_many(repo, edited, "restored")
        events.emit(
            "agent.undone",
            project_id=repo.project_id,
            target=session_id,
            restored=len(restored),
            skipped=len(skipped),
        )
    return {"dry_run": dry_run, "restored": restored, "skipped_human_edited": skipped}


# ------------------------------------------------------------------------ writes
def _log_edit(repo: ProjectRepository, changed: Iterable[Annotation | AnnotationHead]) -> None:
    """Log an edit of some objects; a proposal is no one's annotation yet."""
    history.record_many(repo, (a.image_id for a in changed if not a.is_prediction), "edited")


def _task_schemas(repo: ProjectRepository) -> dict[int, dict[str, ClassSchema]]:
    """Each task's class schemas, by task id and class name, for one request's checks."""
    return repo.class_schemas_by_task()


def _validated(
    annotation: Annotation,
    schemas: dict[int, dict[str, ClassSchema]],
    task_id: int,
    *,
    media: str = "image",
    reconcile: bool = False,
) -> Annotation:
    """Check an annotation's attribute values against its class schema.

    ``reconcile`` keeps the values that still fit and drops the rest, for
    stored values carried across a class's schema change or a relabel.
    In a video, a frame annotation stores only its frame-scoped values; any
    track-scoped values a client sent stay on the annotation until the save
    moves them to its track (``services.video_tracks``), without pulling in
    track-scoped defaults.
    """
    from visiofirm.annotypes.keypoints import validate_skeleton

    schema = schemas.get(task_id, {}).get(annotation.label)
    attributes = schema.attributes if schema is not None else ()
    stored = load_values(annotation.attributes)
    if media == "video" and attributes:
        by_key = {defn.key: defn for defn in attributes}
        unknown = sorted(set(stored) - set(by_key))
        if unknown and not reconcile:
            raise ValidationFailed("Unknown attribute", attribute=unknown[0], known=sorted(by_key))
        frame_defs = [defn for defn in attributes if defn.scope != "track"]
        track_defs = [defn for defn in attributes if defn.scope == "track"]
        known_values = {key: value for key, value in stored.items() if key in by_key}
        frame_raw = {key: value for key, value in known_values.items() if by_key[key].scope != "track"}
        track_raw = {key: value for key, value in known_values.items() if by_key[key].scope == "track"}
        if reconcile:
            values = reconcile_values(frame_defs, frame_raw)
            for key, raw in track_raw.items():
                try:
                    values[key] = clean_value(by_key[key], raw)
                except ValueError:
                    continue
        else:
            values = normalize_values(frame_defs, frame_raw)
            values.update(normalize_values(track_defs, track_raw, apply_defaults=False))
    else:
        values = reconcile_values(attributes, stored) if reconcile else normalize_values(attributes, stored)
    annotation = replace(annotation, attributes=dump_values(values), task_id=task_id)
    if annotation.kind is AnnotationKind.KEYPOINTS:
        validate_skeleton(annotation, schema.skeleton if schema is not None else None)
    return annotation


def parse(repo: ProjectRepository, items: Iterable[AnnotationIn]) -> list[Annotation]:
    """What clients sent, each checked against its task's annotation type.

    An item answers the task it names, else the repository's task: the one
    the request is bound to, or the project's first. Bound to one task, an
    item naming another is refused. Attribute values and keypoint counts are
    checked against the class schema.
    """
    media = repo.setup_type.media
    home = repo.task
    tasks = {t.key: t for t in repo.tasks()}
    schemas = _task_schemas(repo)
    parsed = []
    for item in items:
        if item.track_id is not None:
            if media != "video":
                raise ValidationFailed("track_id is only for video frames", track_id=item.track_id)
            track = repo.track(item.track_id)
            if track.label != item.label:
                raise ValidationFailed(
                    "That track belongs to another class",
                    track_id=item.track_id,
                    track_label=track.label,
                    label=item.label,
                )
        task = home
        if item.task is not None and item.task != home.key:
            if repo.scope is not None or item.task not in tasks:
                raise ValidationFailed("Not a task of this request", task=item.task, tasks=sorted(tasks))
            task = tasks[item.task]
        annotation = item.to_domain(task, media)
        if task.type_key == "text_region":
            from visiofirm.annotypes.ocr import default_meta

            defaults = default_meta(task.config)
            explicit = item.text_meta.model_fields_set if item.text_meta is not None else set()
            meta = annotation.meta or defaults
            for key in ("language", "script", "legibility", "granularity"):
                if key not in explicit and defaults.get(key) is not None:
                    meta[key] = defaults[key]
            annotation = replace(annotation, text_meta=json.dumps(meta, sort_keys=True))
        parsed.append(_validated(annotation, schemas, task.task_id, media=media))
    return parsed


def check_required(repo: ProjectRepository, annotations: Sequence[Annotation | AnnotationHead]) -> None:
    """Refuse an approval that leaves a required attribute empty."""
    schemas = _task_schemas(repo)
    missing: list[dict[str, object]] = []
    tracks: dict[int, dict[str, Any]] = {}
    for annotation in annotations:
        task_id = annotation.task_id if annotation.task_id is not None else repo.task.task_id
        schema = schemas.get(task_id, {}).get(annotation.label)
        if schema is None or not schema.attributes:
            continue
        values = load_values(annotation.attributes)
        if annotation.track_id is not None:
            if annotation.track_id not in tracks:
                try:
                    tracks[annotation.track_id] = load_values(repo.track(annotation.track_id).attributes)
                except NotFound:
                    tracks[annotation.track_id] = {}
            values = {**tracks[annotation.track_id], **values}
        lacking = missing_required(schema.attributes, values)
        if lacking:
            missing.append({"label": annotation.label, "attributes": lacking})
    if missing:
        first = missing[0]
        raise ValidationFailed(
            f"Required attribute missing on {first['label']}: {', '.join(first['attributes'])}",
            missing=missing,
        )


def _settled(repo: ProjectRepository, image_id: int, annotations: Sequence[Annotation]) -> list[Annotation]:
    """An image's masks as one per class, none overlapping; every other kind as it is."""
    masks = [a for a in annotations if a.kind is AnnotationKind.MASK]
    if not masks:
        return list(annotations)
    record = repo.require_image_by_id(image_id)
    others = [a for a in annotations if a.kind is not AnnotationKind.MASK]
    return [*others, *semantic.disjoint(masks, record.height, record.width)]


def _checked_track_video(
    repo: ProjectRepository, image_id: int, annotations: Sequence[Annotation]
) -> list[Annotation]:
    """On the image route, a video frame's tracks must still belong to that video and class."""
    if not any(annotation.track_id is not None for annotation in annotations):
        return list(annotations)
    video_id = repo.video_id_of_image(image_id)
    checked: list[Annotation] = []
    for annotation in annotations:
        if annotation.track_id is not None:
            if video_id is None:
                raise ValidationFailed("track_id is only for video frames", track_id=annotation.track_id)
            track = repo.track(annotation.track_id)
            if track.video_id != video_id:
                raise ValidationFailed(
                    "That track belongs to another video", track_id=annotation.track_id, image_id=image_id
                )
            if track.label != annotation.label:
                raise ValidationFailed(
                    "That track belongs to another class",
                    track_id=annotation.track_id,
                    track_label=track.label,
                    label=annotation.label,
                )
        checked.append(annotation)
    return checked


def prepared(
    repo: ProjectRepository, image_id: int, annotations: Sequence[Annotation], *, reviewed: bool = False
) -> list[Annotation]:
    """An image's annotations checked and as they will be stored; ``reviewed``, they are to be complete.

    This is the slow half of a save, pixel work for a label map. It writes
    nothing, so a caller that opens a transaction does it before.
    """
    ready = _settled(repo, image_id, _checked_track_video(repo, image_id, annotations))
    if reviewed:
        check_required(repo, ready)
    return ready


def save_annotations(
    repo: ProjectRepository,
    image_id: int,
    annotations: Sequence[Annotation],
    *,
    mark_reviewed: bool = True,
    keep_predictions: bool = False,
    if_match: str | None = None,
) -> tuple[int, str]:
    check_etag(repo, image_id, if_match)
    ready = prepared(repo, image_id, annotations, reviewed=mark_reviewed)
    saved = store_annotations(
        repo, image_id, ready, mark_reviewed=mark_reviewed, keep_predictions=keep_predictions
    )
    return saved, etag(repo, image_id)


def store_annotations(
    repo: ProjectRepository,
    image_id: int,
    annotations: Sequence[Annotation],
    *,
    mark_reviewed: bool = True,
    keep_predictions: bool = False,
) -> int:
    """Replace an image's annotations with :func:`prepared` ones; returns how many it has."""
    who = current_actor()
    with journalled(repo, [image_id]):
        saved = repo.replace_annotations(
            image_id,
            annotations,
            user_id=who.user_id,
            mark_reviewed=mark_reviewed,
            keep_predictions=keep_predictions,
            origin=who.origin,
        )
    events.emit(
        "annotations.saved",
        project_id=repo.project_id,
        target=str(image_id),
        count=saved,
        reviewed=mark_reviewed,
    )
    workflow.saved(repo, image_id, who.user_id, submitted=mark_reviewed)
    # An annotator's approval is a submission where a reviewer has the last word.
    approved = mark_reviewed and repo.is_reviewed(image_id)
    history.record_many(
        repo, [image_id], "approved" if approved else "submitted" if mark_reviewed else "draft"
    )
    return saved


def save_frame(
    repo: ProjectRepository,
    video_id: int,
    frame_number: int,
    annotations: Sequence[Annotation],
    *,
    user_id: int,
    mark_reviewed: bool = True,
    draft: bool = False,
) -> int:
    """Replace one video frame's annotations: it becomes a keyframe, or with ``draft`` keeps its predictions."""
    from visiofirm.services import video_tracks

    if frame_number < 0:
        raise ValidationFailed("frame_number must be non-negative", frame_number=frame_number)
    video = repo.require_video(video_id)
    if video.frame_count and frame_number >= video.frame_count:
        raise ValidationFailed(
            "Frame number is beyond the video", frame_number=frame_number, frame_count=video.frame_count
        )
    image_id = repo.frame_image_id(video_id, frame_number)
    prepared = video_tracks.prepare_frame_annotations(repo, video, annotations)
    accepted = mark_reviewed and not draft
    if accepted:
        check_required(repo, prepared)
    return repo.replace_annotations(
        image_id, prepared, user_id=user_id, mark_reviewed=accepted, keep_predictions=draft
    )


def put_predictions(
    repo: ProjectRepository,
    image_id: int,
    annotations: Sequence[Annotation],
    *,
    replace_existing: bool = True,
    if_match: str | None = None,
    origin: str | None = None,
    run_id: str | None = None,
    run_kind: RunKind | None = None,
    run_model: str | None = None,
    run_version: str | None = None,
    run_parameters: Mapping[str, JsonValue] | None = None,
) -> tuple[int, str]:
    """Write proposals for review; human annotations are never touched.

    Every write belongs to a prediction run: an existing one named by
    ``run_id``, or a new run recorded here for this write.
    """
    check_etag(repo, image_id, if_match)
    repo.require_image_by_id(image_id)
    proposals = prepared(repo, image_id, as_proposals(annotations))
    if run_id is not None:
        run = runs.get_run(repo, run_id)
        origin = origin or run.origin
    else:
        run = runs.record_write(
            repo,
            proposals,
            origin=origin,
            kind=run_kind,
            model=run_model,
            version=run_version,
            parameters=run_parameters,
        )
    stored = store_predictions(
        repo, image_id, proposals, origin=origin, run_id=run.id, replace_existing=replace_existing
    )
    return stored, etag(repo, image_id)


def as_proposals(annotations: Iterable[Annotation]) -> list[Annotation]:
    """Annotations as predictions, certain where they do not say how sure they are."""
    return [a if a.confidence is not None else replace(a, confidence=1.0) for a in annotations]


def store_predictions(
    repo: ProjectRepository,
    image_id: int,
    proposals: Sequence[Annotation],
    *,
    origin: str | None,
    run_id: str,
    replace_existing: bool = True,
) -> int:
    """Store :func:`prepared` proposals of one run on an image; returns how many."""
    origin = origin or current_actor().origin
    if origin == "human":
        origin = "model:manual"
    with journalled(repo, [image_id]):
        if replace_existing:
            repo.replace_predictions(image_id)
        stored = repo.add_predictions(
            image_id, [replace(a, run_id=run_id) for a in proposals], origin=origin, run_id=run_id
        )
    # Derived from what is stored by now, and slow where people's own passes are compared.
    after_commit(lambda: annotation_sets.refresh_agreement(repo, image_id))
    events.emit(
        "predictions.written",
        project_id=repo.project_id,
        target=str(image_id),
        count=stored,
        origin=origin,
        run_id=run_id,
    )
    return stored


def patch_annotation(
    repo: ProjectRepository, annotation_id: int, changes: dict[str, Any], *, if_match: str | None = None
) -> Annotation:
    """Relabel or move one annotation (or prediction), keeping its id."""
    current = repo.annotation_by_id(annotation_id)
    check_etag(repo, current.image_id, if_match)
    from visiofirm.annotypes.keypoints import points_of

    is_keypoints = current.kind is AnnotationKind.KEYPOINTS
    payload = {
        "label": current.label,
        "bbox": list(current.box.xywh) if current.box else None,
        "rotation": current.rotation,
        "segmentation": list(current.polygon.points) if current.polygon else None,
        "box3d": current.box3d.as_values() if current.box3d else None,
        "mask": current.mask.as_values() if current.mask else None,
        "attributes": load_values(current.attributes) if current.attributes else None,
        # A pose's box is rebuilt from its joints unless the patch names one.
        "geometry": None if is_keypoints else (json.loads(current.geometry) if current.geometry else None),
        "points": None,
        "keypoints": ([list(point) for point in points_of(current)] if is_keypoints else None),
        "confidence": current.confidence,
        "text": current.text,
        "reading_order": current.reading_order,
        "text_meta": current.meta or None,
        "track_id": current.track_id,
    }
    unknown = set(changes) - set(payload)
    if unknown:
        raise ValidationFailed("Unknown fields", fields=sorted(unknown))
    if current.kind is AnnotationKind.MASK:
        # A label map is one mask per class, sized to the image, none
        # overlapping; only saving the image's annotations as a whole keeps it so.
        raise ValidationFailed(
            "A semantic mask is changed by saving the image's annotations, not one at a time",
            annotation_id=annotation_id,
        )
    if isinstance(changes.get("text_meta"), dict):
        # A partial metadata patch keeps the fields it does not name.
        changes = {**changes, "text_meta": {**(current.meta or {}), **changes["text_meta"]}}
    payload.update(changes)
    if is_keypoints and "keypoints" in changes and "bbox" not in changes:
        payload["bbox"] = None  # the new joints derive their own box
    task = next(t for t in repo.tasks(archived=True) if t.task_id == current.task_id)
    media = repo.setup_type.media
    updated = AnnotationIn.model_validate(payload).to_domain(task, media)
    relabelled = "label" in changes and changes["label"] != current.label
    updated = _validated(
        updated,
        _task_schemas(repo),
        task.task_id,
        media=media,
        reconcile=relabelled and "attributes" not in changes,
    )
    # A prediction stays one: clearing its confidence would silently accept it.
    confidence = (
        current.confidence
        if current.is_prediction and payload["confidence"] is None
        else payload["confidence"]
    )
    updated = replace(updated, confidence=confidence, run_id=current.run_id)
    if media == "video":
        from visiofirm.services import video_tracks

        video_id = repo.video_id_of_image(current.image_id)
        if video_id is None:
            if updated.track_id is not None:
                raise ValidationFailed("track_id is only for video frames", track_id=updated.track_id)
        else:
            video = repo.require_video(video_id)
            if updated.track_id is None and updated.attributes:
                schema = _task_schemas(repo).get(task.task_id, {}).get(updated.label)
                defs = {d.key: d for d in (schema.attributes if schema else ())}
                track_keys = [
                    k for k in load_values(updated.attributes) if defs.get(k) and defs[k].scope == "track"
                ]
                if track_keys:
                    raise ValidationFailed(
                        "Per-track attributes need a track", attribute=track_keys[0], label=updated.label
                    )
            if updated.track_id is not None:
                (updated,) = video_tracks.prepare_frame_annotations(repo, video, [updated])
    if updated.confidence is None and repo.image_reviewed(current.image_id):
        check_required(repo, [updated])
    with journalled(repo, [current.image_id]):
        result = repo.update_annotation(annotation_id, updated, user_id=current_actor().user_id)
    if current.is_prediction and not result.is_prediction:
        history.record_many(repo, [result.image_id], "accepted")
    else:
        _log_edit(repo, [current, result])
    events.emit(
        "annotation.updated",
        project_id=repo.project_id,
        target=str(annotation_id),
        image_id=current.image_id,
        changes=sorted(changes),
    )
    return result


def delete_annotation(
    repo: ProjectRepository, annotation_id: int, *, if_match: str | None = None
) -> Annotation:
    current = repo.annotation_by_id(annotation_id)
    check_etag(repo, current.image_id, if_match)
    with journalled(repo, [current.image_id]):
        removed = repo.delete_annotation(annotation_id)
        if removed.is_prediction:
            record_decisions(repo, [removed], accepted=False)
    _log_edit(repo, [removed])
    events.emit(
        "annotation.deleted",
        project_id=repo.project_id,
        target=str(annotation_id),
        image_id=current.image_id,
        label=removed.label,
    )
    return removed


# --------------------------------------------------------- accept / discard
def record_decisions(
    repo: ProjectRepository, items: Sequence[Annotation | AnnotationHead], *, accepted: bool
) -> None:
    if not items:
        return
    who = current_actor()
    with transaction() as conn:
        conn.execute(
            insert(prediction_decision),
            [
                {
                    "project_id": repo.project_id,
                    "origin": a.origin or "model",
                    "label": a.label,
                    "confidence": a.confidence,
                    "accepted": accepted,
                    "user_id": who.user_id,
                }
                for a in items
            ],
        )


def accept(repo: ProjectRepository, *, dry_run: bool = False, **scope: Any) -> dict[str, Any]:
    matching = repo.predictions_matching(**scope)
    if dry_run:
        return {"dry_run": True, "would_accept": len(matching), **_summary(repo, matching)}
    check_required(repo, matching)
    with journalled(repo, (a.image_id for a in matching)):
        accepted = repo.accept_predictions(user_id=current_actor().user_id, **scope)
        record_decisions(repo, matching, accepted=True)
    history.record_many(repo, (a.image_id for a in matching), "accepted")
    events.emit(
        "predictions.accepted",
        project_id=repo.project_id,
        count=accepted,
        scope={k: v for k, v in scope.items() if v is not None},
    )
    return {"accepted": accepted}


def trust(
    repo: ProjectRepository, *, user_id: int | None, min_confidence: float, video_id: int | None = None
) -> int:
    """Accept every proposal at or above a confidence as it is, for ``user_id`` ("blind trust")."""
    scope = {"min_confidence": min_confidence, "video_id": video_id}
    images = repo.predicted_images(**scope)
    accepted = repo.accept_predictions(user_id=user_id, **scope)
    with acting_as(replace(current_actor(), user_id=user_id)):
        history.record_many(repo, images, "accepted")
    return accepted


def merge_classes(repo: ProjectRepository, sources: Sequence[str], target: str) -> int:
    """Fold some classes into one; returns how many objects were relabelled."""
    images, sets = repo.class_holders([name for name in sources if name != target])
    changed = repo.merge_classes(sources, target)
    history.record_many(repo, images, "edited", set_ids=sets)
    return changed


def delete_class(repo: ProjectRepository, name: str, *, delete_annotations: bool = False) -> int:
    """Remove a class, and its objects when told to; returns how many were deleted."""
    images, sets = repo.class_holders([name])
    removed = repo.delete_class(name, delete_annotations=delete_annotations)
    history.record_many(repo, images, "edited", set_ids=sets)
    return removed


def delete_scope(
    repo: ProjectRepository,
    *,
    image_id: int | None = None,
    video_id: int | None = None,
    frame_range: tuple[int, int] | None = None,
    user_id: int | None = None,
    predictions: bool | None = None,
) -> int:
    """Delete every annotation of an image, a video, some frames or the project; returns how many."""
    scope = {"image_id": image_id, "video_id": video_id, "frame_range": frame_range, "user_id": user_id}
    edited = [] if predictions is True else repo.deletable_images(**scope)
    deleted = repo.delete_annotations(
        **scope, predictions=predictions, unmark_reviewed=predictions is not True
    )
    history.record_many(repo, edited, "edited")
    return deleted


def discard(repo: ProjectRepository, *, dry_run: bool = False, **scope: Any) -> dict[str, Any]:
    matching = repo.predictions_matching(**scope)
    if dry_run:
        return {"dry_run": True, "would_delete": len(matching), **_summary(repo, matching)}
    with journalled(repo, (a.image_id for a in matching)):
        deleted = repo.discard_predictions(**scope)
        record_decisions(repo, matching, accepted=False)
    events.emit("predictions.discarded", project_id=repo.project_id, count=deleted)
    return {"deleted": deleted}


# ------------------------------------------------------------ annotation sets
def _summary(repo: ProjectRepository, items: Sequence[AnnotationHead]) -> dict[str, Any]:
    by_class: dict[str, int] = {}
    for a in items:
        by_class[a.label] = by_class.get(a.label, 0) + 1
    return {"by_class": by_class, "images": sorted(repo.filenames({a.image_id for a in items}).values())}


def delete_many(repo: ProjectRepository, *, dry_run: bool = False, **scope: Any) -> dict[str, Any]:
    """Delete every annotation and/or prediction the scope matches (see
    ``ProjectRepository.annotations_matching``), in one undoable step."""
    matching = repo.annotations_matching(**scope)
    summary = _summary(repo, matching)
    if dry_run:
        return {"dry_run": True, "would_delete": len(matching), **summary}
    with journalled(repo, (a.image_id for a in matching)):
        deleted = repo.delete_annotation_ids([a.annotation_id for a in matching])
        record_decisions(repo, [a for a in matching if a.is_prediction], accepted=False)
    _log_edit(repo, matching)
    events.emit(
        "annotations.deleted", project_id=repo.project_id, count=deleted, by_class=summary["by_class"]
    )
    return {"deleted": deleted, **summary}


def relabel_many(
    repo: ProjectRepository, label: str, *, dry_run: bool = False, **scope: Any
) -> dict[str, Any]:
    """Give every matching annotation and/or prediction the class ``label``."""
    if label not in repo.classes():
        raise ValidationFailed(
            "Not a class of this project: add it first", label=label, classes=repo.classes()
        )
    matching = [a for a in repo.annotations_matching(**scope) if a.label != label]
    tracked = sorted({a.track_id for a in matching if a.track_id is not None})
    if tracked:
        raise ValidationFailed(
            "Relabel a video track through PATCH /tracks/{id}, so every frame follows",
            track_ids=tracked,
        )
    summary = _summary(repo, matching)
    if dry_run:
        return {"dry_run": True, "would_relabel": len(matching), "to": label, **summary}
    schemas = _task_schemas(repo)
    reconciled: dict[int, str | None] = {}
    for annotation in matching:
        task_id = annotation.task_id if annotation.task_id is not None else repo.task.task_id
        schema = schemas.get(task_id, {}).get(label)
        defs = schema.attributes if schema is not None else ()
        values = reconcile_values(defs, load_values(annotation.attributes))
        reconciled[annotation.annotation_id] = dump_values(values)
    with journalled(repo, (a.image_id for a in matching)):
        changed = repo.relabel_annotation_ids(
            [a.annotation_id for a in matching], label, attributes=reconciled
        )
    _log_edit(repo, matching)
    events.emit("annotations.relabelled", project_id=repo.project_id, count=changed, to=label)
    return {"relabelled": changed, "to": label, **summary}


# --------------------------------------------------------------------- flags
def flag(
    repo: ProjectRepository, image_id: int, reason: str, annotation_id: int | None = None
) -> dict[str, Any]:
    repo.require_image_by_id(image_id)
    if annotation_id is not None:
        found = repo.annotation_by_id(annotation_id)
        if found.image_id != image_id:
            raise ValidationFailed("That annotation is on another image", annotation_id=annotation_id)
    who = current_actor()
    with transaction() as conn:
        flag_id = conn.execute(
            insert(annotation_flag).values(
                project_id=repo.project_id,
                image_id=image_id,
                annotation_id=annotation_id,
                reason=reason.strip()[:2000] or "Needs review",
                origin=who.origin,
                created_by=who.user_id,
            )
        ).inserted_primary_key[0]
    events.emit(
        "flag.raised", project_id=repo.project_id, target=str(image_id), reason=reason, flag_id=flag_id
    )
    return get_flag(repo, flag_id)


def _flag_row(row: Row) -> dict[str, Any]:
    out = dict(row._mapping)
    for key in ("created_at", "resolved_at"):
        if out.get(key) is not None:
            out[key] = out[key].isoformat()
    return out


def get_flag(repo: ProjectRepository, flag_id: int) -> dict[str, Any]:
    with connection() as conn:
        row = conn.execute(
            select(annotation_flag).where(
                annotation_flag.c.id == flag_id, annotation_flag.c.project_id == repo.project_id
            )
        ).first()
    if row is None:
        raise NotFound("Flag not found", flag_id=flag_id)
    return _flag_row(row)


def flags(
    repo: ProjectRepository, *, open_only: bool = True, image_id: int | None = None
) -> list[dict[str, Any]]:
    statement = select(annotation_flag).where(annotation_flag.c.project_id == repo.project_id)
    if open_only:
        statement = statement.where(annotation_flag.c.resolved_at.is_(None))
    if image_id is not None:
        statement = statement.where(annotation_flag.c.image_id == image_id)
    with connection() as conn:
        return [_flag_row(r) for r in conn.execute(statement.order_by(annotation_flag.c.id)).all()]


def resolve_flag(repo: ProjectRepository, flag_id: int, resolution: str = "") -> dict[str, Any]:
    get_flag(repo, flag_id)
    with transaction() as conn:
        conn.execute(
            update(annotation_flag)
            .where(annotation_flag.c.id == flag_id)
            .values(resolved_at=_now(), resolved_by=current_actor().user_id, resolution=resolution)
        )
    events.emit("flag.resolved", project_id=repo.project_id, target=str(flag_id))
    return get_flag(repo, flag_id)
