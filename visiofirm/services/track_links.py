"""The tracks that saved objects name: held, then checked, by every way of storing an object of a video."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from functools import partial

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, VideoTrack
from visiofirm.errors import ValidationFailed
from visiofirm.services.annotation_checks import There, carried


@contextmanager
def dropping_emptied(
    repo: ProjectRepository, image_ids: Collection[int], sent: Iterable[Annotation] = ()
) -> Iterator[None]:
    """A track that loses its last object on these held images within goes with it.

    Held at once with the tracks of what is ``sent`` there: one after the other could cross another save.
    """
    if repo.setup_type.media != "video":
        yield
        return
    before = repo.tracks.on_images(image_ids)
    repo.tracks.hold([*before, *(a.track_id for a in sent)])
    yield
    repo.tracks.delete_unused(before)


def check_links(repo: ProjectRepository, on_images: Mapping[int, Sequence[Annotation]]) -> None:
    """:func:`hold_tracks_named` for objects about to be stored on these images."""
    tracked = {
        image_id: named
        for image_id, found in on_images.items()
        if (named := [a for a in found if a.track_id is not None])
    }
    if tracked:
        hold_tracks_named(repo, tracked, repo.videos.of_images(tracked), there=partial(carried, repo))


def hold_tracks_named(
    repo: ProjectRepository,
    on_images: Mapping[int, Sequence[Annotation]],
    videos: Mapping[int, int],
    *,
    there: There,
) -> dict[int, VideoTrack]:
    """The tracks that these objects name, until the caller's transaction ends; ``videos`` has each image's.

    Whoever merges or relabels one meanwhile waits, or has done so and is seen here: a track that is gone, of
    another video or of another class refuses the save. The caller holds the images. An object that is ``there``
    already with this class and track may stay: older versions stored some, and their frames can still be saved.
    """
    held = repo.tracks.hold([a.track_id for objects in on_images.values() for a in objects])
    others: dict[int, list[tuple[Annotation, VideoTrack]]] = {}
    for image_id, objects in on_images.items():
        for annotation in objects:
            if annotation.track_id is None:
                continue
            track = held[annotation.track_id]
            _check_video(track, videos.get(image_id))
            if track.label != annotation.label:
                others.setdefault(image_id, []).append((annotation, track))
    stored = there(others) if others else {}
    for image_id, named in others.items():
        stays = {(a.label, a.track_id) for a in stored.get(image_id, ())}
        for annotation, track in named:
            if (annotation.label, annotation.track_id) not in stays:
                raise _of_another_class(annotation, track)
    return held


def _check_video(track: VideoTrack, video_id: int | None) -> None:
    if video_id is None:
        raise ValidationFailed("track_id is only for video frames", track_id=track.track_id)
    if track.video_id != video_id:
        raise ValidationFailed(
            "That track belongs to another video", track_id=track.track_id, video_id=video_id
        )


def check_class(repo: ProjectRepository, seed: Annotation) -> None:
    """Refuse to follow an object of another class than the track it names."""
    if seed.track_id is not None and (track := repo.tracks.get(seed.track_id)).label != seed.label:
        raise _of_another_class(seed, track)


def _of_another_class(annotation: Annotation, track: VideoTrack) -> ValidationFailed:
    return ValidationFailed(
        f"The '{annotation.label}' object names track {track.track_id}, "
        f"which belongs to another class by now: '{track.label}'",
        track_id=track.track_id,
        track_label=track.label,
        label=annotation.label,
    )
