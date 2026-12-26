"""Persistent video tracks and their attributes.

A track is one object's identity across a video's frames (``video_track``):
its label and its per-track attribute values. Each frame's annotation points
at it through ``annotation.track_id`` and carries the per-frame attribute
values. The tracker, interpolation and frame saves keep that id; the migration
backfilled existing videos by chaining the tracker's own ``match``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from itertools import takewhile
from typing import Literal

from pydantic import JsonValue

from visiofirm import events
from visiofirm.core.fields import (
    AttributeDef,
    ClassSchema,
    clean_value,
    dump_values,
    load_values,
    normalize_values,
    reconcile_values,
)
from visiofirm.db.engine import atomic
from visiofirm.db.records import TrackFrameRow
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, VideoTrack
from visiofirm.errors import ValidationFailed
from visiofirm.schema.class_names import named
from visiofirm.schemas.tracks import TrackAttributeOut, TrackAttributeSet, TrackCreate, TrackOut, TrackUpdate
from visiofirm.services.annotating.locking import holding_tracks
from visiofirm.services.annotation_checks import There
from visiofirm.services.track_links import hold_tracks_named

# How far a value set on a frame goes: to where it changes next, to the end, or no further.
Until = Literal["next", "end", "frame"]


# ------------------------------------------------------------------ schemas
def class_schema_for(repo: ProjectRepository, label: str) -> ClassSchema | None:
    """The class schema of ``label`` in the bound task, else the first active task that has it."""
    if repo.bound_task is not None:
        return repo.classes.schemas().get(label)
    for task in repo.tasks.all():
        found = repo.for_task(task).classes.schemas().get(label)
        if found is not None:
            return found
    return None


def _class_names(repo: ProjectRepository) -> list[str]:
    if repo.bound_task is not None:
        return repo.classes.names()
    names: list[str] = []
    for task in repo.tasks.all():
        for name in repo.for_task(task).classes.names():
            if name not in names:
                names.append(name)
    return names


def track_defs(schema: ClassSchema | None) -> list[AttributeDef]:
    return [defn for defn in schema.attributes if defn.scope == "track"] if schema else []


def _frame_defs(schema: ClassSchema | None) -> list[AttributeDef]:
    return [defn for defn in schema.attributes if defn.scope == "frame"] if schema else []


def schema_for_label(repo: ProjectRepository, label: str) -> ClassSchema | None:
    schema = class_schema_for(repo, label)
    if schema is None and label not in _class_names(repo):
        raise ValidationFailed("Not a class of this project", label=label, classes=_class_names(repo))
    return schema


def _clean(defn: AttributeDef, raw: JsonValue) -> JsonValue:
    if raw is None:
        return None
    if defn.type in ("select", "choice", "text") and raw == "":
        return None
    if defn.type == "multi" and raw == []:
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
    return [track_out(track) for track in repo.tracks.of_video(video_id)]


def create_track(
    repo: ProjectRepository, video_id: int, body: TrackCreate, *, user_id: int | None = None
) -> TrackOut:
    repo.videos.get(video_id)
    label = named(body.label, _class_names(repo))
    schema = schema_for_label(repo, label)
    values = normalize_values(track_defs(schema), body.attributes or {})
    track = repo.tracks.create(video_id, label, attributes=dump_values(values), created_by=user_id)
    events.emit(
        "track.created",
        project_id=repo.project_id,
        target=str(track.track_id),
        video_id=video_id,
        label=track.label,
    )
    return track_out(track)


def update_track(repo: ProjectRepository, track_id: int, body: TrackUpdate) -> TrackOut:
    label = named(body.label, _class_names(repo)) if body.label is not None else None
    with _to_update(repo, track_id, body) as current:
        schema = class_schema_for(repo, current.label) if label is None else schema_for_label(repo, label)
        relabelled = label is not None and label != current.label
        if "attributes" in body.model_fields_set:
            values = normalize_values(track_defs(schema), body.attributes or {})
            repo.tracks.set_attributes(track_id, dump_values(values))
        elif relabelled:
            # A relabelled track keeps only the values the new class still accepts.
            kept = reconcile_values(track_defs(schema), load_values(current.attributes))
            repo.tracks.set_attributes(track_id, dump_values(kept))
        if label is not None:
            repo.tracks.relabel(current, label)
        if relabelled:
            # Frame rows keep only values the new class's schema still accepts.
            defs = _frame_defs(schema)
            fits = {
                row.annotation_id: (
                    row.attributes,
                    dump_values(reconcile_values(defs, load_values(row.attributes))),
                )
                for row in repo.tracks.frame_rows(track_id)
            }
            repo.annotations.set_attributes([(i, new) for i, (old, new) in fits.items() if new != old])
    updated = repo.tracks.get(track_id)
    events.emit(
        "track.updated",
        project_id=repo.project_id,
        target=str(track_id),
        video_id=current.video_id,
        label=updated.label,
        fields=sorted(body.model_fields_set - {"etags"}),
    )
    return track_out(updated)


@contextmanager
def _to_update(repo: ProjectRepository, track_id: int, body: TrackUpdate) -> Iterator[VideoTrack]:
    """The track, held; with its objects where they change, or are to be as the sender read them."""
    if body.label is None and body.etags is None:
        with repo.tracks.changing([track_id], objects=False) as held:
            yield held[track_id]
        return
    with holding_tracks(repo, [track_id], body.etags) as whole:
        if body.label is not None:
            whole.check_active()
        yield whole.tracks[track_id]


def _attribute_of(repo: ProjectRepository, track: VideoTrack, key: str) -> AttributeDef:
    schema = class_schema_for(repo, track.label)
    attributes = {defn.key: defn for defn in (schema.attributes if schema else ())}
    if key not in attributes:
        raise ValidationFailed(
            "Unknown attribute for this track's class", attribute=key, known=list(attributes)
        )
    return attributes[key]


def set_track_attribute(repo: ProjectRepository, track_id: int, body: TrackAttributeSet) -> TrackAttributeOut:
    """Set one value of a track: its own, or that of a run of its frames, by the attribute's scope."""
    track = repo.tracks.get(track_id)
    defn = _attribute_of(repo, track, body.key)
    value = _clean(defn, body.value)
    if defn.scope == "track":
        return _set_on_track(repo, track, defn, value)
    if body.from_frame is None:
        raise ValidationFailed("A per-frame attribute needs from_frame", attribute=defn.key)
    return _set_on_frames(repo, track, defn, value, start=body.from_frame, until=body.until)


def _set_on_track(
    repo: ProjectRepository, track: VideoTrack, defn: AttributeDef, value: JsonValue
) -> TrackAttributeOut:
    track_id = track.track_id
    with repo.tracks.changing([track_id], objects=False) as held:
        _attribute_of(repo, held[track_id], defn.key)  # the class may have changed meanwhile
        repo.tracks.set_attributes(track_id, _with_value(held[track_id].attributes, defn.key, value))
    events.emit(
        "track.updated",
        project_id=repo.project_id,
        target=str(track_id),
        video_id=track.video_id,
        attribute=defn.key,
        scope="track",
    )
    return TrackAttributeOut(track_id=track_id, key=defn.key, value=value, scope="track", updated=1)


def _set_on_frames(
    repo: ProjectRepository,
    track: VideoTrack,
    defn: AttributeDef,
    value: JsonValue,
    *,
    start: int,
    until: Until,
) -> TrackAttributeOut:
    track_id = track.track_id
    with holding_tracks(repo, [track_id], None) as whole:
        whole.check_active()
        _attribute_of(repo, whole.tracks[track_id], defn.key)
        rows = _rows_to_set(whole.rows[track_id], track_id, defn.key, start, until)
        updates = [(row.annotation_id, _with_value(row.attributes, defn.key, value)) for row in rows]
        repo.annotations.set_attributes(updates)
    frames = sorted({row.frame_number for row in rows})
    events.emit(
        "track.updated",
        project_id=repo.project_id,
        target=str(track_id),
        video_id=track.video_id,
        attribute=defn.key,
        scope="frame",
        frames=frames,
    )
    return TrackAttributeOut(
        track_id=track_id,
        key=defn.key,
        value=value,
        scope="frame",
        from_frame=start,
        until=until,
        frames=frames,
        updated=len(rows),
    )


def _with_value(attributes: str | None, key: str, value: JsonValue) -> str | None:
    """Stored values with this one in them, or without it where there is none now."""
    values = load_values(attributes)
    if value is None:
        values.pop(key, None)
    else:
        values[key] = value
    return dump_values(values)


def _rows_to_set(
    rows: Sequence[TrackFrameRow], track_id: int, key: str, start: int, until: Until
) -> list[TrackFrameRow]:
    """A track's objects on the frames from ``start`` that a new value is for."""
    by_frame: dict[int, list[TrackFrameRow]] = {}
    for row in rows:
        if row.frame_number >= start:
            by_frame.setdefault(row.frame_number, []).append(row)
    if start not in by_frame:
        raise ValidationFailed("The track has no annotation on that frame", track_id=track_id, frame=start)

    def value_at(frame: int) -> JsonValue:
        group = by_frame[frame]
        drawn = next((row for row in group if not row.is_prediction), group[0])
        return load_values(drawn.attributes).get(key)

    ordered = sorted(by_frame)
    if until == "frame":
        ordered = [start]
    elif until == "next":
        ordered = list(takewhile(lambda frame: value_at(frame) == value_at(start), ordered))
    return [row for frame in ordered for row in by_frame[frame]]


# ----------------------------------------------------- frame saves & tracking
def _by_scope(schema: ClassSchema, attributes: str) -> tuple[dict[str, JsonValue], dict[str, JsonValue]]:
    """An object's values: its track's, and its own on the frame."""
    keys = {defn.key for defn in track_defs(schema)}
    values = load_values(attributes)
    return (
        {key: value for key, value in values.items() if key in keys},
        {key: value for key, value in values.items() if key not in keys},
    )


@atomic()
def prepare_frames(
    repo: ProjectRepository, video_id: int, frames: Mapping[int, Sequence[Annotation]], *, there: There
) -> dict[int, list[Annotation]]:
    """Check the tracks of a save of these frames of a video, and split per-track values onto the track rows.

    ``frames`` has the objects of each by its image, which the caller holds. Every ``track_id`` must belong to
    this video and class, and appear once on a frame; an object that is ``there`` with a track of another class
    stays as it is. Values for track-scoped attributes are stored on the track, never on the frame row, the last
    frame's last; frame-scoped values stay on the annotation. All rows are checked before any track is changed.
    """
    for objects in frames.values():
        _check_once(objects)
    tracks = hold_tracks_named(repo, frames, dict.fromkeys(frames, video_id), there=there)
    labels = {a.label for objects in frames.values() for a in objects if a.attributes}
    schemas = {label: class_schema_for(repo, label) for label in sorted(labels)}
    values = {track_id: track.attributes for track_id, track in tracks.items()}
    prepared: dict[int, list[Annotation]] = {image_id: [] for image_id in frames}
    for image_id, objects in frames.items():
        for annotation in objects:
            track = tracks[annotation.track_id] if annotation.track_id is not None else None
            schema = schemas.get(annotation.label)
            # Its values are none of that track's.
            of_another_class = track is not None and track.label != annotation.label
            if of_another_class or schema is None or not schema.attributes or not annotation.attributes:
                prepared[image_id].append(annotation)
                continue
            of_track, of_frame = _by_scope(schema, annotation.attributes)
            if of_track:
                if track is None:
                    raise ValidationFailed(
                        "A per-track attribute needs a track",
                        attribute=next(iter(of_track)),
                        label=annotation.label,
                    )
                now = {**load_values(values[track.track_id]), **of_track}
                values[track.track_id] = dump_values(normalize_values(track_defs(schema), now))
            own = replace(annotation, attributes=dump_values(of_frame) if of_frame else None)
            prepared[image_id].append(own)
    for track_id, attributes in values.items():
        if attributes != tracks[track_id].attributes:
            repo.tracks.set_attributes(track_id, attributes)
    return prepared


def _check_once(objects: Sequence[Annotation]) -> None:
    tracked = Counter(a.track_id for a in objects if a.track_id is not None)
    if twice := [track_id for track_id, times in tracked.items() if times > 1]:
        raise ValidationFailed("A track can appear once on a frame", track_id=twice[0])
