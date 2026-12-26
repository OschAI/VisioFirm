"""Undoing what an agent's session changed."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict

from typing_extensions import TypedDict

from visiofirm import events
from visiofirm.db.engine import atomic
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound
from visiofirm.services.annotating import journal
from visiofirm.services.etags import etag
from visiofirm.services.versions import restoring
from visiofirm.services.versions.tracks_back import TracksBack


class Undone(TypedDict):
    dry_run: bool
    restored: list[int]
    skipped_human_edited: list[int]
    objects_without_track: int
    tracks_without_values: list[int]


@atomic()
def undo_session(
    repo: ProjectRepository, session_id: str, *, dry_run: bool = False, force: bool = False
) -> Undone:
    """Restore every image an agent session changed in this project.

    Images a person edited after the agent are skipped unless ``force``: no work of theirs is lost silently.
    """
    before, after = journal.states(repo, session_id)
    if not dry_run:
        restoring.hold(repo, before)  # a save meanwhile waits, or is seen below
    restored, skipped, edited = [], [], []
    for image_id, data in before.items():
        if not _is_there(repo, image_id):
            continue
        current = etag(repo, image_id)
        left = after.get(image_id)
        if not force and left is not None and current != left.etag:
            skipped.append(image_id)
            continue
        restored.append(image_id)
        if not dry_run and journal.accepted(data.rows) != journal.accepted(repo.annotations.rows(image_id)):
            edited.append(image_id)
    tracks = TracksBack()
    if not dry_run:
        tracks = _restore(repo, before, after, restored)
        repo.saves.record_many(edited, "restored")
        events.emit(
            "agent.undone",
            project_id=repo.project_id,
            target=session_id,
            restored=len(restored),
            skipped=len(skipped),
            **asdict(tracks),
        )
    return {
        "dry_run": dry_run,
        "restored": restored,
        "skipped_human_edited": skipped,
        "objects_without_track": tracks.objects_without_track,
        "tracks_without_values": tracks.tracks_without_values,
    }


def _is_there(repo: ProjectRepository, image_id: int) -> bool:
    try:
        repo.images.get(image_id)
    except NotFound:
        return False
    return True


def _restore(
    repo: ProjectRepository,
    before: Mapping[int, journal.Before],
    after: Mapping[int, journal.After],
    image_ids: Sequence[int],
) -> TracksBack:
    """Put these images back to what they were ``before``, and say what became of the tracks."""
    on_now = _put_tracks_back(repo, before, after, image_ids)
    rows_then = {image_id: before[image_id].rows for image_id in image_ids}
    back, tracks = restoring.to_restore(repo, rows_then)
    for image_id, rows in back.items():
        repo.annotations.restore(image_id, rows)
        # One approved all along keeps who approved it, and when.
        if repo.images.is_reviewed(image_id) != before[image_id].reviewed:
            repo.images.set_reviewed([image_id], None, reviewed=before[image_id].reviewed)
    repo.tracks.delete_unused(on_now)
    return tracks


def _put_tracks_back(
    repo: ProjectRepository,
    before: Mapping[int, journal.Before],
    after: Mapping[int, journal.After],
    image_ids: Sequence[int],
) -> set[int]:
    """The tracks of these images as they were before, those gone too; gives those the images are on until now.

    One that the session gave another class gets its own again, unless somebody gave it a third one since, or
    it has objects on a frame that stays as it is.
    """
    now = repo.annotations.by_image(image_ids, predictions=None).values()
    on_now = {a.track_id for annotations in now for a in annotations if a.track_id is not None}
    then: dict[int, journal.Track] = {}
    left: dict[int, str] = {}
    for image_id in image_ids:
        for track in before[image_id].tracks:
            then.setdefault(track.track_id, track)
        if image_id in after:
            left.update({track.track_id: track.label for track in after[image_id].tracks})
    there = repo.tracks.hold(repo.tracks.those_there(then.keys() | on_now))
    gone = {track_id: (t.video_id, t.label) for track_id, t in then.items() if track_id not in there}
    _, made = repo.tracks.bring_back(gone)
    for track_id in made:
        repo.tracks.set_attributes(track_id, then[track_id].attributes)
    for track_id, was in then.items():
        held = there.get(track_id)
        if held is None or held.label == was.label or held.label != left.get(track_id):
            continue
        if {row.image_id for row in repo.tracks.frame_rows(track_id)}.issubset(image_ids):
            repo.tracks.relabel(held, was.label)
            repo.tracks.set_attributes(track_id, was.attributes)
    return on_now
