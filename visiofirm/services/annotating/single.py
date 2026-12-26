"""Changing or deleting one annotation."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace

from pydantic import JsonValue

from visiofirm import events
from visiofirm.annotypes.coordinates import points_of
from visiofirm.core.actor import current as current_actor
from visiofirm.core.fields import (
    load_values,
)
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import ValidationFailed
from visiofirm.schema.class_names import named
from visiofirm.schemas.annotations import AnnotationIn
from visiofirm.services import video_tracks
from visiofirm.services.annotating.locking import holding_its_image
from visiofirm.services.annotating.records import log_edit
from visiofirm.services.annotation_checks import (
    check_classes,
    check_required,
    check_whole,
    validated,
)
from visiofirm.services.track_links import dropping_emptied


def patch_annotation(
    repo: ProjectRepository,
    annotation_id: int,
    changes: Mapping[str, JsonValue],
    *,
    if_match: str | None = None,
) -> Annotation:
    """Relabel or move one annotation (or prediction), keeping its id."""
    with holding_its_image(repo, annotation_id, if_match):
        current = repo.annotations.get(annotation_id)
        image_id = _image_of(current)
        updated = _changed(repo, image_id, current, changes)
        with dropping_emptied(repo, [image_id], [updated]):
            if repo.setup_type.media == "video":
                updated = _on_its_frame(repo, image_id, current, updated)
            if updated.confidence is None and repo.images.is_reviewed(image_id):
                check_required(repo, [updated])
            result = repo.annotations.update(annotation_id, updated, user_id=current_actor().user_id)
        if current.is_prediction and not result.is_prediction:
            repo.saves.record_many([image_id], "accepted")
        else:
            log_edit(repo, [current, result])
        events.emit(
            "annotation.updated",
            project_id=repo.project_id,
            target=str(annotation_id),
            image_id=image_id,
            changes=sorted(changes),
        )
        return result


def _changed(
    repo: ProjectRepository, image_id: int, current: Annotation, changes: Mapping[str, JsonValue]
) -> Annotation:
    """An annotation with ``changes``, checked as if it were sent whole."""
    sent = AnnotationIn.model_validate(_payload(current, changes))
    task = next(t for t in repo.tasks.all(archived=True) if t.task_id == current.task_id)
    media = repo.setup_type.media
    updated = sent.to_domain(task, media)
    if updated.label != current.label:
        label = named(updated.label, repo.classes.names_by_task().get(task.task_id, ()))
        updated = replace(updated, label=label)
        check_classes(repo, {image_id: [updated]}, there=lambda _: {image_id: [current]})
    check_whole(repo, {image_id: [updated]}, there=lambda _: {image_id: [current]})
    updated = validated(
        updated,
        repo.classes.schemas_by_task(),
        task.task_id,
        media=media,
        reconcile=updated.label != current.label and "attributes" not in changes,
    )
    # A prediction stays one: clearing its confidence would silently accept it.
    confidence = current.confidence if sent.confidence is None else sent.confidence
    return replace(updated, confidence=confidence, run_id=current.run_id)


def _payload(current: Annotation, changes: Mapping[str, JsonValue]) -> dict[str, object]:
    """An annotation as a client would send it whole, with ``changes``."""
    is_keypoints = current.kind is AnnotationKind.KEYPOINTS
    whole: dict[str, object] = {
        "label": current.label,
        "bbox": list(current.box.xywh) if current.box else None,
        "rotation": current.rotation,
        "segmentation": list(current.polygon.points) if current.polygon else None,
        "box3d": current.box3d.as_values() if current.box3d else None,
        "mask": current.mask.as_values() if current.mask else None,
        "attributes": load_values(current.attributes) if current.attributes else None,
        # A pose's box is rebuilt from its joints unless the patch names one.
        "geometry": json.loads(current.geometry) if current.geometry and not is_keypoints else None,
        "points": None,
        "keypoints": [list(point) for point in points_of(current)] if is_keypoints else None,
        "confidence": current.confidence,
        "text": current.text,
        "reading_order": current.reading_order,
        "text_meta": current.meta or None,
        "track_id": current.track_id,
    }
    if unknown := changes.keys() - whole.keys():
        raise ValidationFailed("Unknown fields", fields=sorted(unknown))
    if current.kind is AnnotationKind.MASK:
        # A label map is one mask per class, sized to the image, none
        # overlapping; only saving the image's annotations as a whole keeps it so.
        raise ValidationFailed(
            "A semantic mask is changed by saving the image's annotations, not one at a time",
            annotation_id=current.annotation_id,
        )
    whole.update(changes)
    if isinstance(meta := changes.get("text_meta"), dict):
        whole["text_meta"] = {**current.meta, **meta}  # the fields that it does not name stay
    if is_keypoints and "keypoints" in changes and "bbox" not in changes:
        whole["bbox"] = None  # the new joints derive their own box
    return whole


def _on_its_frame(
    repo: ProjectRepository, image_id: int, current: Annotation, updated: Annotation
) -> Annotation:
    """The object checked against its video's tracks; its per-track values go to its track."""
    video_id = repo.videos.of_image(image_id)
    if video_id is None:
        if updated.track_id is not None:
            raise ValidationFailed("track_id is only for video frames", track_id=updated.track_id)
        return updated
    if updated.track_id is not None:
        [prepared] = video_tracks.prepare_frames(
            repo, video_id, {image_id: [updated]}, there=lambda _: {image_id: [current]}
        )[image_id]
        return prepared
    if updated.attributes and updated.task_id is not None:
        schema = repo.classes.schemas_by_task().get(updated.task_id, {}).get(updated.label)
        of_track = {d.key for d in (schema.attributes if schema else ()) if d.scope == "track"}
        for key in load_values(updated.attributes):
            if key in of_track:
                raise ValidationFailed(
                    "Per-track attributes need a track", attribute=key, label=updated.label
                )
    return updated


def _image_of(annotation: Annotation) -> int:
    if annotation.image_id is None:
        raise ValidationFailed("This annotation is on no image", annotation_id=annotation.annotation_id)
    return annotation.image_id


def delete_annotation(
    repo: ProjectRepository, annotation_id: int, *, if_match: str | None = None
) -> Annotation:
    with holding_its_image(repo, annotation_id, if_match):
        with dropping_emptied(repo, [_image_of(repo.annotations.get(annotation_id))]):
            removed = repo.annotations.delete(annotation_id)
        if removed.is_prediction:
            repo.predictions.record_decisions([removed], accepted=False)
        log_edit(repo, [removed])
    events.emit(
        "annotation.deleted",
        project_id=repo.project_id,
        target=str(annotation_id),
        image_id=removed.image_id,
        label=removed.label,
    )
    return removed
