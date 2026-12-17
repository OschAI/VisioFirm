"""Persistent video tracks and their attributes.

A track is one object's identity across a video's frames (``video_track``):
its label and its per-track attribute values. Each frame's annotation points
at it through ``annotation.track_id`` and carries the per-frame attribute
values. The tracker, interpolation and frame saves keep that id; the migration
backfilled existing videos by chaining the tracker's own ``match``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from visiofirm import events
from visiofirm.db.repository import ProjectRepository, TrackFrameRow
from visiofirm.domain import Annotation, VideoRecord, VideoTrack
from visiofirm.errors import ValidationFailed
from visiofirm.fields import (
    AttributeDef,
    ClassSchema,
    clean_value,
    dump_values,
    load_values,
    normalize_values,
    reconcile_values,
)
from visiofirm.schemas import (
    TrackAttributeOut,
    TrackAttributeSet,
    TrackCreate,
    TrackOut,
    TrackUpdate,
)

Keyframes = Mapping[int, Sequence[Annotation]]


# ------------------------------------------------------------------ schemas
def class_schema_for(repo: ProjectRepository, label: str) -> ClassSchema | None:
    """The class schema of ``label`` in the bound task, else the first active task that has it."""
    if repo.scope is not None:
        return repo.class_schemas().get(label)
    for task in repo.tasks():
        found = repo.for_task(task).class_schemas().get(label)
        if found is not None:
            return found
    return None


def _class_names(repo: ProjectRepository) -> list[str]:
    if repo.scope is not None:
        return repo.classes()
    names: list[str] = []
    for task in repo.tasks():
        for name in repo.for_task(task).classes():
            if name not in names:
                names.append(name)
    return names


def _track_defs(schema: ClassSchema | None) -> list[AttributeDef]:
    return [defn for defn in schema.attributes if defn.scope == "track"] if schema else []


def _frame_defs(schema: ClassSchema | None) -> list[AttributeDef]:
    return [defn for defn in schema.attributes if defn.scope == "frame"] if schema else []


def _schema_for_label(repo: ProjectRepository, label: str) -> ClassSchema | None:
    schema = class_schema_for(repo, label)
    if schema is None and label not in _class_names(repo):
        raise ValidationFailed("Not a class of this project", label=label, classes=_class_names(repo))
    return schema


def _clean(defn: AttributeDef, raw: Any) -> Any:
    if raw is None:
        return None
    if defn.type in ("select", "choice", "text") and raw == "":
        return None
    if defn.type == "multi" and isinstance(raw, (list, tuple)) and not raw:
        return None
    try:
        return clean_value(defn, raw)
    except ValueError as exc:
        raise ValidationFailed(f"Attribute {defn.key}: {exc}", attribute=defn.key, type=defn.type) from None


# --------------------------------------------------------------------- output
def track_out(track: VideoTrack) -> TrackOut:
    return TrackOut(
        id=track.track_id,
        video_id=track.video_id,
        label=track.label,
        attributes=load_values(track.attributes),
        created_by=track.created_by,
        created_at=track.created_at or None,
    )


def list_tracks(repo: ProjectRepository, video_id: int) -> list[TrackOut]:
    return [track_out(track) for track in repo.tracks(video_id)]


def create_track(
    repo: ProjectRepository, video_id: int, body: TrackCreate, *, user_id: int | None = None
) -> TrackOut:
    repo.require_video(video_id)
    schema = _schema_for_label(repo, body.label)
    values = normalize_values(_track_defs(schema), body.attributes or {})
    track = repo.create_track(video_id, body.label, attributes=dump_values(values), created_by=user_id)
    events.emit(
        "track.created",
        project_id=repo.project_id,
        target=str(track.track_id),
        video_id=video_id,
        label=track.label,
    )
    return track_out(track)


def update_track(repo: ProjectRepository, track_id: int, body: TrackUpdate) -> TrackOut:
    current = repo.track(track_id)
    label = body.label
    schema = class_schema_for(repo, label) if label is not None else class_schema_for(repo, current.label)
    if label is not None:
        schema = _schema_for_label(repo, label)
    attributes: str | None = None
    change_attributes = "attributes" in body.model_fields_set
    if change_attributes:
        values = normalize_values(_track_defs(schema), body.attributes or {})
        attributes = dump_values(values)
    elif label is not None and label != current.label:
        # A relabelled track keeps only the values the new class still accepts.
        change_attributes = True
        attributes = dump_values(reconcile_values(_track_defs(schema), load_values(current.attributes)))
    updated = repo.update_track(
        track_id, label=label, attributes=attributes, change_attributes=change_attributes
    )
    if label is not None and label != current.label:
        # Frame rows keep only values the new class's schema still accepts.
        updates = [
            (
                row.annotation_id,
                dump_values(reconcile_values(_frame_defs(schema), load_values(row.attributes))),
            )
            for row in repo.track_frame_rows(track_id)
        ]
        repo.update_annotation_attributes(updates)
    events.emit(
        "track.updated",
        project_id=repo.project_id,
        target=str(track_id),
        video_id=current.video_id,
        label=updated.label,
        fields=sorted(body.model_fields_set),
    )
    return track_out(updated)


def set_track_attribute(repo: ProjectRepository, track_id: int, body: TrackAttributeSet) -> TrackAttributeOut:
    track = repo.track(track_id)
    schema = class_schema_for(repo, track.label)
    defn = next((d for d in (schema.attributes if schema else ()) if d.key == body.key), None)
    if defn is None:
        known = [d.key for d in (schema.attributes if schema else ())]
        raise ValidationFailed("Unknown attribute for this track's class", attribute=body.key, known=known)
    value = _clean(defn, body.value)
    if defn.scope == "track":
        values = load_values(track.attributes)
        if value is None:
            values.pop(defn.key, None)
        else:
            values[defn.key] = value
        repo.update_track(track_id, attributes=dump_values(values), change_attributes=True)
        events.emit(
            "track.updated",
            project_id=repo.project_id,
            target=str(track_id),
            video_id=track.video_id,
            attribute=defn.key,
            scope="track",
        )
        return TrackAttributeOut(
            track_id=track_id,
            key=defn.key,
            value=value,
            scope="track",
            from_frame=None,
            until=None,
            frames=[],
            updated=1,
        )

    if body.from_frame is None:
        raise ValidationFailed("A per-frame attribute needs from_frame", attribute=defn.key)
    rows = repo.track_frame_rows(track_id)
    by_frame: dict[int, list[TrackFrameRow]] = {}
    for row in rows:
        by_frame.setdefault(row.frame_number, []).append(row)
    if body.from_frame not in by_frame:
        raise ValidationFailed(
            "The track has no annotation on that frame", track_id=track_id, frame=body.from_frame
        )

    def value_at(frame: int) -> Any:
        group = by_frame[frame]
        chosen = next((row for row in group if not row.is_prediction), group[0])
        return load_values(chosen.attributes).get(defn.key)

    ordered = sorted(by_frame)
    base = value_at(body.from_frame)
    if body.until == "frame":
        affected = [body.from_frame]
    elif body.until == "end":
        affected = [frame for frame in ordered if frame >= body.from_frame]
    else:
        affected = []
        for frame in ordered:
            if frame < body.from_frame:
                continue
            if frame > body.from_frame and value_at(frame) != base:
                break
            affected.append(frame)
    updates: list[tuple[int, str | None]] = []
    for frame in affected:
        for row in by_frame[frame]:
            values = load_values(row.attributes)
            if value is None:
                values.pop(defn.key, None)
            else:
                values[defn.key] = value
            updates.append((row.annotation_id, dump_values(values)))
    repo.update_annotation_attributes(updates)
    events.emit(
        "track.updated",
        project_id=repo.project_id,
        target=str(track_id),
        video_id=track.video_id,
        attribute=defn.key,
        scope="frame",
        frames=affected,
    )
    return TrackAttributeOut(
        track_id=track_id,
        key=defn.key,
        value=value,
        scope="frame",
        from_frame=body.from_frame,
        until=body.until,
        frames=affected,
        updated=len(updates),
    )


# ----------------------------------------------------- frame saves & tracking
@dataclass(frozen=True, slots=True)
class _Link:
    label: str
    box: Any


def _geometry_box(annotation: Annotation) -> Any:
    if annotation.box is not None:
        return annotation.box
    if annotation.polygon is not None:
        return annotation.polygon.bbox
    return None


def prepare_frame_annotations(
    repo: ProjectRepository,
    video: VideoRecord,
    annotations: Sequence[Annotation],
) -> list[Annotation]:
    """Check a frame save's tracks and split per-track values onto the track rows.

    Every ``track_id`` must belong to this video and class, and appear once on
    the frame. Values for track-scoped attributes are stored on the track,
    never on the frame row; frame-scoped values stay on the annotation. All
    rows are checked before any track is changed.
    """
    prepared: list[Annotation] = []
    track_updates: dict[int, str] = {}
    seen_tracks: set[int] = set()
    for annotation in annotations:
        track: VideoTrack | None = None
        if annotation.track_id is not None:
            if annotation.track_id in seen_tracks:
                raise ValidationFailed("A track can appear once on a frame", track_id=annotation.track_id)
            seen_tracks.add(annotation.track_id)
            track = repo.track(annotation.track_id)
            if track.video_id != video.video_id:
                raise ValidationFailed(
                    "That track belongs to another video",
                    track_id=annotation.track_id,
                    video_id=video.video_id,
                )
            if track.label != annotation.label:
                raise ValidationFailed(
                    "That track belongs to another class",
                    track_id=annotation.track_id,
                    track_label=track.label,
                    label=annotation.label,
                )
        schema = class_schema_for(repo, annotation.label)
        defs = list(schema.attributes) if schema else []
        if not defs or not annotation.attributes:
            prepared.append(annotation)
            continue
        by_key = {defn.key: defn for defn in defs}
        values = load_values(annotation.attributes)
        track_values = {
            key: value for key, value in values.items() if by_key.get(key) and by_key[key].scope == "track"
        }
        frame_values = {
            key: value
            for key, value in values.items()
            if not (by_key.get(key) and by_key[key].scope == "track")
        }
        if track_values:
            if track is None:
                raise ValidationFailed(
                    "A per-track attribute needs a track",
                    attribute=next(iter(track_values)),
                    label=annotation.label,
                )
            stored = load_values(track.attributes)
            stored.update(track_values)
            track_updates[track.track_id] = dump_values(normalize_values(_track_defs(schema), stored))
        prepared.append(replace(annotation, attributes=dump_values(frame_values) if frame_values else None))
    for track_id, attributes in track_updates.items():
        repo.update_track(track_id, attributes=attributes, change_attributes=True)
    return prepared


def ensure_keyframe_tracks(
    repo: ProjectRepository,
    video: VideoRecord,
    keyframes: Mapping[int, Sequence[Annotation]],
    *,
    created_by: int | None = None,
) -> dict[int, list[Annotation]]:
    """Give every keyframe seed a persistent track, pairing objects across keyframes.

    The pairing is ``tracker.match``: same label, nearest centre. Existing
    track ids are kept (objects sharing one are the same object); a chain that
    joins two different tracks merges the later into the earlier. Saved
    keyframe rows are linked to their track so the editor shows the id.
    """
    from visiofirm.tracker import match

    frames = sorted(keyframes)
    updated: dict[int, list[Annotation]] = {frame: list(keyframes[frame]) for frame in frames}
    for frame in frames:
        for annotation in updated[frame]:
            if annotation.track_id is not None:
                track = repo.track(annotation.track_id)
                if track.video_id != video.video_id:
                    raise ValidationFailed(
                        "A keyframe names a track of another video",
                        track_id=annotation.track_id,
                        frame=frame,
                    )
                if track.label != annotation.label:
                    raise ValidationFailed(
                        "A keyframe names a track of another class",
                        track_id=annotation.track_id,
                        track_label=track.label,
                        label=annotation.label,
                        frame=frame,
                    )

    nodes: list[tuple[int, int]] = [
        (frame, index) for frame in frames for index in range(len(updated[frame]))
    ]
    parent: dict[tuple[int, int], tuple[int, int]] = {}

    def find(node: tuple[int, int]) -> tuple[int, int]:
        while parent.setdefault(node, node) != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a: tuple[int, int], b: tuple[int, int]) -> None:
        root_a, root_b = find(a), find(b)
        if root_a != root_b:
            parent[root_b] = root_a

    by_track: dict[int, tuple[int, int]] = {}
    for node in nodes:
        annotation = updated[node[0]][node[1]]
        if annotation.track_id is not None:
            if annotation.track_id in by_track:
                union(by_track[annotation.track_id], node)
            else:
                by_track[annotation.track_id] = node

    for start, end in zip(frames, frames[1:]):
        first = updated[start]
        second = updated[end]
        usable_first = [i for i, a in enumerate(first) if a.box is not None]
        usable_second = [j for j, a in enumerate(second) if a.box is not None]
        pairs = match([first[i] for i in usable_first], [second[j] for j in usable_second])
        for i, j in pairs:
            union((start, usable_first[i]), (end, usable_second[j]))

    components: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for node in nodes:
        components.setdefault(find(node), []).append(node)

    for members in components.values():
        members.sort()
        annotations = [updated[frame][index] for frame, index in members]
        label = annotations[0].label
        schema = class_schema_for(repo, label)
        ids = sorted({a.track_id for a in annotations if a.track_id is not None})
        if ids:
            kept = ids[0]
            for other in ids[1:]:
                repo.merge_tracks(other, kept)
        else:
            values = normalize_values(_track_defs(schema), {})
            track = repo.create_track(
                video.video_id, label, attributes=dump_values(values), created_by=created_by
            )
            kept = track.track_id
        for frame, index in members:
            updated[frame][index] = replace(updated[frame][index], track_id=kept)

    # Link the saved human keyframe rows to their tracks, by class and nearest centre.
    saved = repo.video_annotations(video.video_id)
    for frame in frames:
        rows = [a for a in saved.get(frame, []) if not a.is_prediction and a.annotation_id is not None]
        seeds = [(i, a) for i, a in enumerate(updated[frame]) if a.track_id is not None]
        paired_rows = [(row, _geometry_box(row)) for row in rows]
        usable_seeds = [(i, a, _geometry_box(a)) for i, a in seeds if _geometry_box(a) is not None]
        usable_rows = [(row, box) for row, box in paired_rows if box is not None]
        if not usable_seeds or not usable_rows:
            continue
        pairs = match(
            [_Link(a.label, box) for _, a, box in usable_seeds],
            [_Link(row.label, box) for row, box in usable_rows],
        )
        for i, j in pairs:
            seed = usable_seeds[i][1]
            row = usable_rows[j][0]
            if row.annotation_id is not None and row.track_id != seed.track_id:
                repo.set_annotation_track([row.annotation_id], seed.track_id)
    return updated


def track_frame_attributes(repo: ProjectRepository, video_id: int) -> dict[int, dict[str, dict[str, Any]]]:
    """Per-frame attribute values of each track, by track id and frame number (for SDK/debug)."""
    out: dict[int, dict[str, dict[str, Any]]] = {}
    for track in repo.tracks(video_id):
        rows = repo.track_frame_rows(track.track_id)
        frames: dict[str, dict[str, Any]] = {}
        for row in rows:
            frames[str(row.frame_number)] = load_values(row.attributes)
        out[track.track_id] = frames
    return out
