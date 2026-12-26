"""The tracks of objects that an undo or a merge brings back: there again if they are gone since."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import NamedTuple

from pydantic import JsonValue

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation

Row = dict[str, JsonValue]


@dataclass(frozen=True, slots=True)
class TracksBack:
    """What became of the tracks, for whoever asked for the undo or the merge."""

    objects_without_track: int = 0  # the track is of another class or video by now
    tracks_without_values: list[int] = field(
        default_factory=list
    )  # made again: what else they had is not known


class _Link(NamedTuple):
    """An object about to come back to an image, by its class and the track it had."""

    image_id: int
    label: str
    track_id: int


def with_tracks(
    repo: ProjectRepository, found: Mapping[int, Sequence[Annotation]]
) -> tuple[dict[int, list[Annotation]], TracksBack]:
    """Objects by image, their tracks there again. The caller holds the images."""
    links = [
        _Link(image_id, a.label, a.track_id)
        for image_id, items in found.items()
        for a in items
        if a.track_id is not None
    ]
    lost, made = _lost(repo, links)
    linked = {
        image_id: [replace(a, track_id=None) if (image_id, a.label, a.track_id) in lost else a for a in items]
        for image_id, items in found.items()
    }
    return linked, TracksBack(sum(link in lost for link in links), made)


def rows_with_tracks(
    repo: ProjectRepository, found: Mapping[int, Sequence[Row]]
) -> tuple[dict[int, list[Row]], TracksBack]:
    """:func:`with_tracks` for the stored rows of objects."""
    links = [
        _Link(image_id, str(row["label"]), track_id)
        for image_id, rows in found.items()
        for row in rows
        if isinstance(track_id := row.get("track_id"), int)
    ]
    lost, made = _lost(repo, links)
    linked = {
        image_id: [
            {**row, "track_id": None} if (image_id, row["label"], row.get("track_id")) in lost else row
            for row in rows
        ]
        for image_id, rows in found.items()
    }
    return linked, TracksBack(sum(link in lost for link in links), made)


def _lost(repo: ProjectRepository, links: Collection[_Link]) -> tuple[set[_Link], list[int]]:
    """The objects whose track is not theirs any more, and the tracks that were made again."""
    if not links:
        return set(), []
    videos = repo.videos.of_images({link.image_id for link in links})
    # A track that is gone gets the class of its first object.
    named = {
        link.track_id: (videos[link.image_id], link.label)
        for link in sorted(links, reverse=True)
        if link.image_id in videos
    }
    held, made = repo.tracks.bring_back(named)
    there = {track_id: (track.video_id, track.label) for track_id, track in held.items()}
    lost = {link for link in links if there.get(link.track_id) != (videos.get(link.image_id), link.label)}
    return lost, made
