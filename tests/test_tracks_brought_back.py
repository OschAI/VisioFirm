"""An undo and a merge bring back objects whose track is gone or has changed since: the track returns with them."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import ensure_organisation
from sqlalchemy import insert, select

from visiofirm import events
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.engine import atomic, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import agent_session, users
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.schemas.assists import UndoResult
from visiofirm.schemas.tracks import TrackUpdate
from visiofirm.services import video_tracks
from visiofirm.services.annotating import saving, undoing
from visiofirm.services.versions import branches, committing, merging, reading
from visiofirm.services.versions.tracks_back import with_tracks

Told = tuple[int, list[int]]
Back = Callable[[ProjectRepository, Callable[[], object]], Told]


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    """A video with one car on two frames, on a track of its own, and a second track."""
    folder = tmp_path / f"Back{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    made.classes.add(["car", "bus"])
    video_id = made.videos.add(VideoRecord(0, str(made.videos_dir / "c.mp4"), "c.mp4", 1.0, 5.0, 5, 64, 48))
    assert video_id is not None
    one, _ = made.tracks.create(video_id, "car"), made.tracks.create(video_id, "car")
    for number in (0, 1):
        box = Annotation("car", AnnotationKind.RECT, box=BBox(1, 1, 5, 5), track_id=one.track_id)
        saving.save_frame(made, video_id, number, [box], user_id=None)
    return made


def _empty(repo: ProjectRepository) -> None:
    """As the page does, whose drafts keep the track."""
    for number in (0, 1):
        saving.save_frame(repo, repo.videos.all()[0].video_id, number, [], user_id=None, draft=True)


def _undone(repo: ProjectRepository, change: Callable[[], object]) -> Told:
    """An assistant empties the frames, then somebody changes the tracks, then the assistant's work is undone."""
    session = uuid.uuid4().hex
    with transaction() as conn:
        user_id = conn.execute(select(users.c.id)).scalars().first()
        conn.execute(insert(agent_session).values(id=session, user_id=user_id, title="t", model="m"))
    with acting_as(Actor(user_id=user_id, kind="agent", session_id=session)):
        _empty(repo)
    change()
    result = UndoResult.model_validate(undoing.undo_session(repo, session))
    assert len(result.restored) == 2
    return result.objects_without_track, result.tracks_without_values


def _merged(repo: ProjectRepository, change: Callable[[], object]) -> Told:
    """A branch moved the boxes; main's are emptied and its tracks changed; the branch is merged."""
    committing.commit(repo, "cars")
    branches.create_branch(repo, "kept")
    drawn = {r.image_id: repo.annotations.of_image(r.image_id) for r in repo.images.all()}
    for image_id, found in drawn.items():
        branches.write_branch(repo, "kept", image_id, [replace(a, box=BBox(2, 2, 5, 5)) for a in found])
    _empty(repo)
    change()
    committing.commit(repo, "none")
    result = merging.merge(repo, "kept", strategy="theirs")
    assert result["images_applied"] == 2
    assert reading.uncommitted(repo) == 0
    return result["objects_without_track"], result["tracks_without_values"]


def _links(repo: ProjectRepository) -> list[int | None]:
    return [a.track_id for r in repo.images.all() for a in repo.annotations.of_image(r.image_id)]


def _first(repo: ProjectRepository) -> int:
    return repo.tracks.of_video(repo.videos.all()[0].video_id)[0].track_id


@pytest.mark.parametrize("bring_back", [_undone, _merged])
def test_a_track_that_is_gone_returns_with_its_objects(clip: ProjectRepository, bring_back: Back) -> None:
    [one, two] = clip.tracks.of_video(clip.videos.all()[0].video_id)
    clip.tracks.set_attributes(one.track_id, '{"plate":"A"}')
    told = bring_back(clip, lambda: clip.tracks.merge(one.track_id, two.track_id))
    known = bring_back is _undone  # the session's journal has its values; of a version's, the person is told
    assert told == (0, [] if known else [one.track_id])
    assert _links(clip) == [one.track_id] * 2
    back = clip.tracks.get(one.track_id)
    assert (back.video_id, back.label, back.attributes) == (
        one.video_id,
        "car",
        '{"plate":"A"}' if known else None,
    )


@pytest.mark.parametrize("gone", [True, False])
@pytest.mark.parametrize(("bring_back", "kind"), [(_undone, "agent.undone"), (_merged, "branch.merged")])
def test_the_event_tells_the_same(
    clip: ProjectRepository, monkeypatch: pytest.MonkeyPatch, bring_back: Back, kind: str, gone: bool
) -> None:
    [one, two] = clip.tracks.of_video(clip.videos.all()[0].video_id)
    clip.tracks.set_attributes(one.track_id, '{"plate":"A"}')
    said: dict[str, dict] = {}
    monkeypatch.setattr(events, "emit", lambda name, **details: said.update({name: details}))

    def change() -> None:
        if gone:
            clip.tracks.merge(one.track_id, two.track_id)
        else:
            video_tracks.update_track(clip, one.track_id, TrackUpdate(label="bus"))

    told = bring_back(clip, change)
    bare = [] if bring_back is _undone else [one.track_id]
    assert told == ((0, bare) if gone else (2, []))
    assert (said[kind]["objects_without_track"], said[kind]["tracks_without_values"]) == told


@pytest.mark.parametrize("bring_back", [_undone, _merged])
def test_an_object_returns_without_a_track_that_has_another_class_now(
    clip: ProjectRepository, bring_back: Back
) -> None:
    track = _first(clip)
    told = bring_back(clip, lambda: video_tracks.update_track(clip, track, TrackUpdate(label="bus")))
    assert told == (2, [])
    assert _links(clip) == [None, None]
    assert clip.tracks.get(track).label == "bus"


@pytest.mark.parametrize("bring_back", [_undone, _merged])
def test_a_track_that_is_as_it_was_keeps_its_objects(clip: ProjectRepository, bring_back: Back) -> None:
    track = _first(clip)
    assert bring_back(clip, lambda: None) == (0, [])
    assert _links(clip) == [track] * 2


def test_a_track_of_another_project_is_not_taken(clip: ProjectRepository, tmp_path: Path) -> None:
    """Before ids were kept from being given twice, a version could name one that somebody else has by now."""
    other = ProjectRepository.create(
        tmp_path / f"Other{uuid.uuid4().hex[:8]}",
        name="Other",
        setup_type=SetupType.VIDEO_DETECTION,
        org_id=ensure_organisation(),
    )
    video_id = other.videos.add(VideoRecord(0, "/o.mp4", "o.mp4", 1.0, 5.0, 5, 64, 48))
    assert video_id is not None
    theirs = other.tracks.create(video_id, "car")
    [image_id, *_] = [record.image_id for record in clip.images.all()]
    [named] = [replace(a, track_id=theirs.track_id) for a in clip.annotations.of_image(image_id)]
    with atomic():
        found, back = with_tracks(clip, {image_id: [named]})
    assert [a.track_id for a in found[image_id]] == [None]
    assert (back.objects_without_track, back.tracks_without_values) == (1, [])
    assert other.tracks.get(theirs.track_id) == theirs


def test_a_track_whose_id_another_video_has_is_not_taken(clip: ProjectRepository) -> None:
    video_id = clip.videos.add(VideoRecord(0, "/second.mp4", "second.mp4", 1.0, 5.0, 5, 64, 48))
    assert video_id is not None
    elsewhere = clip.tracks.create(video_id, "car").track_id
    image_id = clip.images.all()[0].image_id
    [named] = [replace(a, track_id=elsewhere) for a in clip.annotations.of_image(image_id)]
    with atomic():
        found, back = with_tracks(clip, {image_id: [named]})
    assert [a.track_id for a in found[image_id]] == [None]
    assert back.objects_without_track == 1


def test_a_track_that_objects_of_two_classes_name_gets_the_class_of_the_first(
    clip: ProjectRepository,
) -> None:
    [first, second] = [record.image_id for record in clip.images.all()]
    [car] = clip.annotations.of_image(first)
    gone = max(track.track_id for track in clip.tracks.of_video(clip.videos.all()[0].video_id)) + 1000
    there = {second: [replace(car, track_id=gone)], first: [replace(car, track_id=gone, label="bus")]}
    with atomic():
        found, back = with_tracks(clip, there)
    assert clip.tracks.get(gone).label == "bus"
    assert (found[first][0].track_id, found[second][0].track_id) == (gone, None)
    assert (back.objects_without_track, back.tracks_without_values) == (1, [gone])
