"""Changes of a whole track, on every frame that it is on: each in one transaction, all of it or nothing.

Whoever saves a frame meanwhile waits, or is seen: a change that tells the tags of the frames it was made for
is refused where one has another by now.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from visiofirm import events
from visiofirm.core.fields import dump_values, load_values, normalize_values
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import VideoTrack
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.schemas.tracks import TrackChanged, TrackPutBack
from visiofirm.services.annotating import many
from visiofirm.services.annotating.locking import check_active, holding_tracks
from visiofirm.services.etags import frame_etags, named_frames
from visiofirm.services.video_tracks import schema_for_label, track_defs, track_out

Seen = Mapping[int, str]


def split_track(
    repo: ProjectRepository, track_id: int, at_frame: int, *, seen: Seen | None = None, user_id: int | None
) -> TrackChanged:
    """Put what a track has from a frame on to a new track of the same class and values."""
    with holding_tracks(repo, [track_id], seen) as whole:
        whole.check_active()
        track, rows = whole.tracks[track_id], whole.rows[track_id]
        moved = [row for row in rows if row.frame_number >= at_frame]
        if not moved or len(moved) == len(rows):
            raise ValidationFailed(
                "A track is split at a frame after its first one, and up to its last one",
                track_id=track_id,
                at_frame=at_frame,
                first=rows[0].frame_number if rows else None,
                last=rows[-1].frame_number if rows else None,
            )
        made = repo.tracks.create(
            track.video_id, track.label, attributes=track.attributes, created_by=user_id
        )
        repo.tracks.move([row.annotation_id for row in moved], made.track_id)
        repo.project_scope.mark_changed({row.image_id for row in moved})
        frames = {row.frame_number for row in moved}
        _tell(repo, "track.created", made, frames=frames, other=track_id)
        _tell(repo, "track.updated", track, frames=frames, other=made.track_id)
        return _changed(repo, track.video_id, frames, made)


def merge_tracks(
    repo: ProjectRepository, track_id: int, into: int, *, seen: Seen | None = None
) -> TrackChanged:
    """Put all that a track has on another one, which keeps its values, and gets those that only the first has."""
    if track_id == into:
        raise ValidationFailed("A track is merged into another one", track_id=track_id)
    with holding_tracks(repo, [track_id, into], seen) as whole:
        whole.check_active()
        frames, there = ({row.frame_number for row in whole.rows[one]} for one in (track_id, into))
        if shared := sorted(frames & there):
            raise Conflict(
                f"Both tracks are on {named_frames(shared)}: an object is on a frame once", frames=shared
            )
        repo.tracks.join(whole.tracks[track_id], whole.tracks[into])
        repo.project_scope.mark_changed({row.image_id for row in whole.rows[track_id]})
        merged = repo.tracks.get(into)
        _tell(repo, "track.updated", merged, frames=frames, other=track_id)
        _tell(repo, "track.deleted", whole.tracks[track_id], frames=frames, other=into)
        return _changed(repo, merged.video_id, frames, merged)


def delete_track(repo: ProjectRepository, track_id: int, *, seen: Seen | None = None) -> TrackChanged:
    """Delete a track with all its objects; suggestions among them are rejected."""
    with holding_tracks(repo, [track_id], seen) as whole:
        whole.check_active()
        rows = whole.rows[track_id]
        many.delete_many(repo, AnnotationScope(annotation_ids=[row.annotation_id for row in rows]))
        repo.tracks.delete_unused([track_id])
        frames = {row.frame_number for row in rows}
        _tell(repo, "track.deleted", whole.tracks[track_id], frames=frames)
        return _changed(repo, whole.tracks[track_id].video_id, frames)


def put_back(
    repo: ProjectRepository,
    video_id: int,
    wanted: TrackPutBack,
    held: Mapping[int, VideoTrack],
    frames: Collection[int],
    *,
    user_id: int | None,
) -> VideoTrack:
    """Give a held track the class and values it is to have, or make it anew, beside a save of these frames."""
    schema = schema_for_label(repo, wanted.label)
    values = dump_values(normalize_values(track_defs(schema), wanted.attributes))
    track = held.get(wanted.id)
    if wanted.was is None:
        if track is not None:
            raise Conflict("That track is there again", track_id=wanted.id)
        made = repo.tracks.create(video_id, wanted.label, attributes=values, created_by=user_id)
        _tell(repo, "track.created", made)
        return made
    now = track and (track.video_id, track.label, load_values(track.attributes))
    if track is None or now != (video_id, wanted.was.label, wanted.was.attributes):
        raise Conflict(
            "Somebody changed the track since you read it, so nothing was stored", track_id=wanted.id
        )
    if track.label != wanted.label:
        rows = repo.tracks.frame_rows(wanted.id)
        check_active(wanted.id, rows)
        elsewhere = {row.frame_number for row in rows}.difference(frames)
        if elsewhere:
            others = sorted(elsewhere)
            raise Conflict(
                f"The track is on {named_frames(others)} as well, which would keep the other class",
                track_id=wanted.id,
                frames=others,
            )
        repo.tracks.relabel(track, wanted.label)
    repo.tracks.set_attributes(wanted.id, values)
    back = repo.tracks.get(wanted.id)
    _tell(repo, "track.updated", back)
    return back


def _changed(
    repo: ProjectRepository, video_id: int, frames: Collection[int], track: VideoTrack | None = None
) -> TrackChanged:
    left = None if track is None else track_out(track)
    return TrackChanged(track=left, etags=frame_etags(repo, video_id, frames))


def _tell(
    repo: ProjectRepository,
    action: str,
    track: VideoTrack,
    *,
    frames: Collection[int] = (),
    other: int | None = None,
) -> None:
    """``other`` is the track that these frames went to or came from."""
    events.emit(
        action,
        project_id=repo.project_id,
        target=str(track.track_id),
        video_id=track.video_id,
        label=track.label,
        frames=sorted(frames),
        other_track=other,
    )
