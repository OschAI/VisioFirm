"""Saving many frames of a video, and the tracks they are on, in one transaction."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace

from visiofirm.db.engine import atomic
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, VideoTrack
from visiofirm.schemas.tracks import TrackPutBack, VideoSaved
from visiofirm.services import whole_tracks
from visiofirm.services.annotating.locking import holding
from visiofirm.services.annotating.saving import images_of_frames, store_frames
from visiofirm.services.etags import check_frames, frame_etags
from visiofirm.services.video_tracks import track_out

Frames = Mapping[int, Sequence[Annotation]]


def save_frames(
    repo: ProjectRepository,
    video_id: int,
    frames: Frames,
    *,
    seen: Mapping[int, str],
    tracks: Sequence[TrackPutBack] = (),
    user_id: int | None,
    mark_reviewed: bool = True,
    draft: bool = False,
) -> VideoSaved:
    """:func:`~visiofirm.services.annotating.saving.save_frame` for many frames, all of them or none.

    A frame that has a tag in ``seen`` is refused where it has another by now. The ``tracks`` become as they
    say first; one that a frame leaves without an object goes.
    """
    video = repo.videos.get(video_id)
    images = images_of_frames(repo, video, frames)
    with atomic(), repo.columns_once():
        if tracks:
            repo.tracks.hold_frames([wanted.id for wanted in tracks])
        with holding(repo, images.values()) as held:
            check_frames(repo, video_id, seen)
            before = repo.tracks.on_images(images.values())
            there = _held(repo, frames, tracks, before)
            back = {
                wanted.id: whole_tracks.put_back(repo, video_id, wanted, there, frames, user_id=user_id)
                for wanted in tracks
            }
            store_frames(
                repo,
                video,
                {number: [_on_its_track(a, back) for a in sent] for number, sent in frames.items()},
                images,
                held=held,
                user_id=user_id,
                reviewed=mark_reviewed,
                draft=draft,
            )
            repo.tracks.delete_unused(before)
            return VideoSaved(
                etags=frame_etags(repo, video_id, frames),
                tracks={named: track_out(repo.tracks.get(track.track_id)) for named, track in back.items()},
            )


def _held(
    repo: ProjectRepository, frames: Frames, tracks: Sequence[TrackPutBack], before: Collection[int]
) -> dict[int, VideoTrack]:
    """Every track that this names or leaves, held at once: one frame after the other could cross another save."""
    named = {a.track_id for annotations in frames.values() for a in annotations if a.track_id is not None}
    gone = {wanted.id for wanted in tracks if wanted.was is None}
    again = repo.tracks.those_there(gone)
    return repo.tracks.hold({*before, *named, *(wanted.id for wanted in tracks)} - (gone - again.keys()))


def _on_its_track(annotation: Annotation, back: Mapping[int, VideoTrack]) -> Annotation:
    track = back.get(annotation.track_id) if annotation.track_id is not None else None
    return annotation if track is None else replace(annotation, track_id=track.track_id)
