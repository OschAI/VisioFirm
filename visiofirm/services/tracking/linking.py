"""One track for each object of the keyframes, the same on all of them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise

from visiofirm.core.fields import dump_values, normalize_values
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, BBox, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.inference.tracking.kinds import Keyframes
from visiofirm.inference.tracking.pairing import match
from visiofirm.services.track_links import check_class
from visiofirm.services.video_tracks import class_schema_for, track_defs

# An object of the keyframes: its frame, and its place there.
Node = tuple[int, int]


class _Chains:
    """Which objects are one, as they are found out: a union-find over them."""

    def __init__(self) -> None:
        self._parent: dict[Node, Node] = {}

    def head(self, node: Node) -> Node:
        while (parent := self._parent.setdefault(node, node)) != node:
            self._parent[node] = node = self._parent[parent]
        return node

    def join(self, first: Node, second: Node) -> None:
        self._parent[self.head(second)] = self.head(first)


@dataclass(frozen=True, slots=True)
class _Placed:
    label: str
    box: BBox | None
    annotation: Annotation

    @classmethod
    def of(cls, one: Annotation) -> _Placed:
        box = one.polygon.bbox if one.box is None and one.polygon is not None else one.box
        return cls(one.label, box, one)


def ensure_keyframe_tracks(
    repo: ProjectRepository, video: VideoRecord, keyframes: Keyframes, *, created_by: int | None = None
) -> dict[int, list[Annotation]]:
    """Give every keyframe seed a persistent track, pairing objects across keyframes.

    The pairing is ``match``: same label, nearest centre. Existing
    track ids are kept (objects sharing one are the same object); a chain that
    joins two different tracks merges the later into the earlier. Saved
    keyframe rows are linked to their track so the editor shows the id.
    """
    seeds = {n: list(keyframes[n]) for n in sorted(keyframes)}
    for n, group in seeds.items():
        for one in group:
            if one.track_id is None:
                continue
            if repo.tracks.get(one.track_id).video_id != video.video_id:
                raise ValidationFailed(
                    "A keyframe names a track of another video", track_id=one.track_id, frame=n
                )
            check_class(repo, one)
    for members in _chained(seeds):
        track_id = _track_of(repo, video, [seeds[n][at] for n, at in members], created_by)
        for n, at in members:
            seeds[n][at] = replace(seeds[n][at], track_id=track_id)
    _link_saved(repo, video, seeds)
    return seeds


def _chained(seeds: Mapping[int, Sequence[Annotation]]) -> list[list[Node]]:
    """The objects that are one, by their track or by their place on the next keyframe."""
    chains = _Chains()
    nodes = [(n, at) for n, group in seeds.items() for at in range(len(group))]
    first_of: dict[int, Node] = {}
    for n, at in nodes:
        if (track_id := seeds[n][at].track_id) is not None:
            chains.join(first_of.setdefault(track_id, (n, at)), (n, at))
    for start, end in pairwise(seeds):
        for i, j in match(seeds[start], seeds[end]):
            chains.join((start, i), (end, j))
    together: dict[Node, list[Node]] = {}
    for node in nodes:
        together.setdefault(chains.head(node), []).append(node)
    return list(together.values())


def _track_of(
    repo: ProjectRepository, video: VideoRecord, objects: Sequence[Annotation], created_by: int | None
) -> int:
    ids = sorted({one.track_id for one in objects if one.track_id is not None})
    if ids:
        for other in ids[1:]:
            repo.tracks.merge(other, ids[0])
        return ids[0]
    label = objects[0].label
    values = normalize_values(track_defs(class_schema_for(repo, label)), {})
    made = repo.tracks.create(video.video_id, label, attributes=dump_values(values), created_by=created_by)
    return made.track_id


def _link_saved(
    repo: ProjectRepository, video: VideoRecord, seeds: Mapping[int, Sequence[Annotation]]
) -> None:
    """Link the saved human keyframe rows to their tracks, by class and nearest centre."""
    saved = repo.videos.annotations(video.video_id)
    for n, group in seeds.items():
        rows = [_Placed.of(one) for one in saved.get(n, ()) if not one.is_prediction]
        for i, j in match([_Placed.of(one) for one in group], rows):
            row, track_id = rows[j].annotation, group[i].track_id
            if row.annotation_id is not None and track_id is not None and track_id != row.track_id:
                repo.tracks.link(row.annotation_id, track_id)
