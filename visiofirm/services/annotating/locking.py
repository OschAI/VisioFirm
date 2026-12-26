"""The images of a change, held from before it reads them until it is stored, and on record for an agent."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace

from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import atomic
from visiofirm.db.records import TrackFrameRow
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import AnnotationHead, VideoTrack
from visiofirm.errors import Conflict, FramesChanged, ValidationFailed
from visiofirm.services.annotating import journal
from visiofirm.services.etags import check_etag, check_frames, named_frames


@contextmanager
def holding(repo: ProjectRepository, image_ids: Iterable[int | None]) -> Iterator[list[int]]:
    """One transaction that has these images before it reads what it changes on them, on record for an agent.

    Whoever else changes one of them waits, and then reads what this stored. Gives those still there.
    """
    wanted = {image_id for image_id in image_ids if image_id is not None}
    with repo.project_scope.holding(wanted) as held, journal.journalled(repo, held):
        yield held


@contextmanager
def changing(
    repo: ProjectRepository,
    find: Callable[[AnnotationScope], list[AnnotationHead]],
    wanted: AnnotationScope,
) -> Iterator[tuple[AnnotationScope, list[AnnotationHead]]]:
    """The same for the images on which ``find`` finds something: what it is about there, and what it finds."""
    with holding(repo, [a.image_id for a in find(wanted)]) as held:
        there = replace(wanted, image_ids=held)
        yield there, find(there)


@contextmanager
def holding_its_image(repo: ProjectRepository, annotation_id: int, if_match: str | None) -> Iterator[None]:
    """The same for the image an annotation is on, refused if it changed since ``if_match``."""
    image_id = repo.annotations.get(annotation_id).image_id
    with holding(repo, [image_id]):
        if image_id is not None:
            check_etag(repo, image_id, if_match)
        yield


@dataclass(frozen=True, slots=True)
class WholeTracks:
    """Some tracks of one video, held with all that is on them."""

    tracks: Mapping[int, VideoTrack]
    rows: Mapping[int, Sequence[TrackFrameRow]]

    def check_active(self) -> None:
        """Refuse to change the objects while some are an archived task's, which nothing changes."""
        for track_id, rows in self.rows.items():
            check_active(track_id, rows)


def check_active(track_id: int, rows: Iterable[TrackFrameRow]) -> None:
    """:meth:`WholeTracks.check_active` for the objects of one track."""
    if any(row.archived for row in rows):
        raise Conflict(
            "The track has objects of an archived task, which stay as they are: bring the task back first",
            track_id=track_id,
        )


@contextmanager
def holding_tracks(
    repo: ProjectRepository, track_ids: Collection[int], seen: Mapping[int, str] | None
) -> Iterator[WholeTracks]:
    """One transaction that has every frame of these tracks' video, then the tracks; on record for an agent.

    Refused where a frame that they are on is not as ``seen``, when that is given.
    """
    with atomic():
        repo.tracks.hold_frames(track_ids)
        videos = {repo.tracks.get(track_id).video_id for track_id in track_ids}
        if len(videos) > 1:
            raise ValidationFailed("These tracks belong to two videos", track_ids=sorted(track_ids))
        found = _on_tracks(repo, track_ids)
        images = {row.image_id for rows in found.values() for row in rows}
        if seen is not None:
            on = {row.frame_number for rows in found.values() for row in rows}
            check_frames(repo, videos.pop(), seen, on)
        with journal.journalled(repo, images):
            held = repo.tracks.hold(track_ids)
            # A frame that was registered meanwhile is not held, and its save may have been first.
            rows = _on_tracks(repo, track_ids)
            if new := [row.frame_number for of in rows.values() for row in of if row.image_id not in images]:
                raise FramesChanged(f"Somebody saved {named_frames(new)} meanwhile; try again", frames=new)
            yield WholeTracks(held, rows)


def _on_tracks(repo: ProjectRepository, track_ids: Collection[int]) -> dict[int, list[TrackFrameRow]]:
    return {track_id: repo.tracks.frame_rows(track_id) for track_id in track_ids}
