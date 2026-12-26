"""Storing what was read: the only place where an import writes annotations.

Reading is over when this begins. It stores some images at a time, each time in a transaction of its own, so that
other people's work waits for a moment and not for the whole import. An import that is cut off has stored whole
images only, with a run that counts them; the others are as they were, and importing the same files again replaces
all of them.
"""

from __future__ import annotations

import time
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace

from visiofirm.db.engine import atomic, connection, let_others_write
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.workflow import set_stage
from visiofirm.domain import Annotation
from visiofirm.services import runs
from visiofirm.services.imports.cvat import FoundTrack
from visiofirm.services.imports.since import ClassesSince

# How long one transaction may take, as others wait for it, and how much is in the first; an object counts one.
SECONDS_AT_ONCE = 0.15
FIRST, LEAST, MOST = 1000, 100, 20_000
AN_IMAGE = 5  # what an image costs beside its objects


def store_objects(
    repo: ProjectRepository, found: Mapping[int, list[Annotation]], source: str, classes: ClassesSince
) -> int:
    """Replace the work of the repository's task on these images; ``source`` is where it came from.

    Images deleted since they were matched are left out, and those keep their work that have an object whose
    class is gone since; gives how many were stored.
    """
    stored = 0
    run_id: str | None = None
    for batch in _batches({image_id: len(objects) for image_id, objects in found.items()}):
        with _changing(repo), repo.project_scope.holding(batch) as held:
            if not held:
                continue
            classes.look(repo)
            there = set(held)
            fitted = {i: classes.fitted(found[i]) for i in batch if i in there}
            kept = {i: objects for i, objects in fitted.items() if objects is not None}
            if unfit := fitted.keys() - kept.keys():
                classes.keeps(repo.images.filenames(sorted(unfit)).values())
            if kept:
                run_id = _store(repo, kept, source, run_id)
            stored += len(kept)
    return stored


def store_empty(repo: ProjectRepository, image_ids: Collection[int]) -> None:
    """Images that a file says have nothing on them are done, unless they have annotations here."""
    if image_ids:
        with _changing(repo):
            drawn = {record.image_id for record in repo.images.annotated()}
            set_stage(
                repo.project_id, sorted(set(image_ids) - drawn), "done", only_from=("new", "in_progress")
            )


@contextmanager
def _changing(repo: ProjectRepository) -> Iterator[None]:
    """One transaction, for which the project's classes and tasks stay as they are."""
    with atomic(), repo.columns_once(), connection() as conn:
        repo.project_scope.lock(conn)
        yield


def _batches(objects: Mapping[int, int]) -> Iterator[list[int]]:
    """The keys in their order, some at a time, by how many ``objects`` each has.

    What else wants to write has its turn in between. The next batch is as large as the time that the last one
    took allows: a slow disk or a busy server gets smaller ones.
    """
    batch: list[int] = []
    room, used = FIRST, 0
    for key, count in objects.items():
        if batch and used + AN_IMAGE + count > room:
            began = time.monotonic()
            yield batch
            took = max(time.monotonic() - began, 0.001)
            room = min(MOST, max(LEAST, int(used * SECONDS_AT_ONCE / took)))
            let_others_write()
            batch, used = [], 0
        batch.append(key)
        used += AN_IMAGE + count
    if batch:
        yield batch


def _store(
    repo: ProjectRepository, found: Mapping[int, list[Annotation]], source: str, run_id: str | None
) -> str:
    """One transaction's images; gives the import's run, which the first one makes."""
    drawn = {
        image_id: objects
        for image_id, objects in found.items()
        if not objects or any(a.confidence is None for a in objects)
    }
    counted = run_id is not None and runs.is_there(repo, run_id)
    if run_id is None or not counted:
        run_id = runs.create_import_run(repo, drawn, model=repo.tasks.current().type_key, source=source).id
    for image_id, objects in drawn.items():
        repo.annotations.replace(
            image_id, objects, user_id=None, mark_reviewed=False, keep_predictions=True, run_id=run_id
        )
    # Predictions alone never replace a person's work; they replace old proposals.
    if proposed := {image_id: objects for image_id, objects in found.items() if image_id not in drawn}:
        repo.predictions.put(proposed, origin="import", run_id=run_id, replace=True)
    repo.saves.record_many(drawn, "imported")
    set_stage(repo.project_id, drawn, "done", only_from=("new", "in_progress"))  # it is done work
    if counted:  # last, as every write takes the project's tasks before its runs
        runs.add_to_import_run(repo, run_id, drawn)
    return run_id


def store_tracks(
    repo: ProjectRepository, video_id: int, tracks: list[FoundTrack], classes: ClassesSince
) -> set[int]:
    """Replace the work on the frames that these tracks have objects on; gives those frames' images.

    A frame with an object whose class is gone since keeps its work. A track of an earlier import that loses its
    last object goes. Raises ``NotFound`` when the video was
    deleted since it was matched.
    """
    frames: dict[int, list[tuple[int, Annotation]]] = {}  # each object with the place of its track
    for place, track in enumerate(tracks):
        for number, annotation in track.shapes:
            frames.setdefault(number, []).append((place, annotation))
    filename = repo.videos.get(video_id).name
    stored: set[int] = set()
    made: dict[int, int] = {}  # a track is made with its first object, so none is without
    for batch in _batches({number: len(objects) for number, objects in frames.items()}):
        with _changing(repo):
            there = {track.track_id: track for track in repo.tracks.of_video(video_id)}
            classes.look(repo)
            made = {place: track_id for place, track_id in made.items() if track_id in there}
            names = {place: there[track_id].label for place, track_id in made.items()}
            fitted = {number: _fitted(frames[number], names, classes) for number in batch}
            kept = {number: objects for number, objects in fitted.items() if objects is not None}
            classes.keeps(f"{filename}, frame {number}" for number in batch if number not in kept)
            images = {number: repo.videos.frame_image_id(video_id, number) for number in kept}
            with repo.project_scope.holding(images.values()):
                before = repo.tracks.hold_imported_on(images.values())  # as in a save, before the video
                _make_tracks(repo, video_id, tracks, made, kept.values(), classes)
                for number, image_id in images.items():
                    objects = [replace(a, track_id=made[place]) for place, a in kept[number]]
                    repo.annotations.replace(image_id, objects, user_id=None, mark_reviewed=False)
                repo.tracks.delete_unused(before)
        stored |= set(images.values())
    return stored


def _fitted(
    objects: list[tuple[int, Annotation]], names: Mapping[int, str], classes: ClassesSince
) -> list[tuple[int, Annotation]] | None:
    """A frame's objects as their classes are by now, or None; one whose track is there has the class of that."""
    fitted = classes.fitted([held for place, held in objects if place not in names])
    if fitted is None:
        return None
    rest = iter(fitted)
    found: list[tuple[int, Annotation]] = []
    for place, held in objects:
        label = names[place] if place in names else next(rest).label
        values = classes.values(held.label, held.attributes, of_track=False)
        found.append((place, replace(held, label=label, attributes=values)))
    return found


def _make_tracks(
    repo: ProjectRepository,
    video_id: int,
    tracks: list[FoundTrack],
    made: dict[int, int],
    frames: Iterable[list[tuple[int, Annotation]]],
    classes: ClassesSince,
) -> None:
    """Those of these frames' objects that are not there yet, with the class that the objects have."""
    wanted = {place: held.label for objects in frames for place, held in objects if place not in made}
    for place, label in sorted(wanted.items()):
        values = classes.values(tracks[place].label, tracks[place].attributes, of_track=True)
        made[place] = repo.tracks.create(video_id, label, attributes=values, created_by=None).track_id
