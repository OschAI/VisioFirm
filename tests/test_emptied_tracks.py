"""A track whose last object goes, goes with it, whatever took the object; an undo or a merge brings both back."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import insert

from tests.test_whole_tracks import _box, _on, _tracks, _video, clip_in
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import agent_session
from visiofirm.schemas.annotations import AnnotationIn
from visiofirm.schemas.batch import AnnotationBatch
from visiofirm.services.annotating import many, proposals, saving, single, undoing
from visiofirm.services.annotating.batch import save_batch
from visiofirm.services.tracking import running
from visiofirm.services.versions import branches, committing, merging

Way = Callable[[ProjectRepository, list[int]], object]


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    """As in test_whole_tracks: the track of the second car is on the frames 8 and 9 alone."""
    return clip_in(tmp_path)


def _ids(repo: ProjectRepository, images: list[int]) -> list[int]:
    return [a.annotation_id for a in repo.annotations.matching(AnnotationScope(image_ids=images))]


def _suggested(repo: ProjectRepository, images: list[int]) -> None:
    """The second car becomes a suggestion."""
    two = _tracks(repo)[1]
    for image_id in images:
        saving.save_annotations(
            repo, image_id, [_box("car", two, confidence=0.5)], mark_reviewed=False, keep_predictions=True
        )


def _clear(repo: ProjectRepository, images: list[int]) -> object:
    return many.clear(repo, AnnotationScope(video_id=_video(repo), frame_range=(8, 9)))


def _delete_many(repo: ProjectRepository, images: list[int]) -> object:
    return many.delete_many(repo, AnnotationScope(annotation_ids=_ids(repo, images)))


def _one_by_one(repo: ProjectRepository, images: list[int]) -> object:
    return [single.delete_annotation(repo, annotation_id) for annotation_id in _ids(repo, images)]


def _on_another_track(repo: ProjectRepository, images: list[int]) -> object:
    change = {"track_id": _tracks(repo)[0]}
    return [single.patch_annotation(repo, annotation_id, change) for annotation_id in _ids(repo, images)]


def _save_images(repo: ProjectRepository, images: list[int]) -> object:
    return [saving.save_annotations(repo, image_id, []) for image_id in images]


def _save_frames(repo: ProjectRepository, images: list[int]) -> object:
    return [saving.save_frame(repo, _video(repo), number, [], user_id=None) for number in (8, 9)]


def _discard(repo: ProjectRepository, images: list[int]) -> object:
    _suggested(repo, images)
    return proposals.discard(repo, AnnotationScope(image_ids=images))


def _suggest_others(repo: ProjectRepository, images: list[int]) -> object:
    _suggested(repo, images)
    return [proposals.put_predictions(repo, image_id, []) for image_id in images]


def _track_again(repo: ProjectRepository, images: list[int]) -> object:
    _suggested(repo, images)
    return running.store(repo, _video(repo), {}, "track:x", (8, 9), {"car"})


@pytest.mark.parametrize(
    "way",
    [
        _clear,
        _delete_many,
        _one_by_one,
        _on_another_track,
        _save_images,
        _save_frames,
        _discard,
        _suggest_others,
        _track_again,
    ],
)
def test_a_track_goes_with_its_last_object_and_not_before(clip: ProjectRepository, way: Way) -> None:
    first, two, bus = _tracks(clip)
    eighth, ninth = (clip.videos.frame_image_id(_video(clip), number) for number in (8, 9))
    if way not in (_clear, _save_frames, _track_again):  # which name both frames at once
        way(clip, [eighth])
        assert _on(clip)[two] == ("car", [9])
    way(clip, [eighth, ninth])
    assert _tracks(clip) == [first, bus]


def test_a_draft_of_a_frame_keeps_the_track_it_leaves(clip: ProjectRepository) -> None:
    """The page saves as one works: its undo sends the object again, on the track it was on."""
    before = _on(clip)
    for boxes in ([], [_box("car", _tracks(clip)[1])]):
        for number in (8, 9):
            saving.save_frame(clip, _video(clip), number, boxes, user_id=None, draft=True)
    assert _on(clip) == before


def test_an_agents_deletion_comes_back_with_its_track(clip: ProjectRepository) -> None:
    init_db()
    name = f"tr{uuid.uuid4().hex[:8]}"
    create_user("Track", "Agent", name, f"{name}@test.local", "pw-long-enough", "acme")
    owner = get_user_by_username(name)
    assert owner is not None
    session, before, two = uuid.uuid4().hex, _on(clip), _tracks(clip)[1]
    with transaction() as conn:
        conn.execute(insert(agent_session).values(id=session, user_id=owner.id, channel="mcp"))
    with acting_as(Actor(user_id=owner.id, kind="agent", session_id=session)):
        _clear(clip, [])
    assert two not in _tracks(clip)
    undoing.undo_session(clip, session)
    assert _on(clip) == before
    assert clip.tracks.get(two).attributes == '{"plate":"B"}'


def test_a_merge_takes_an_emptied_track_away_and_brings_it_back(clip: ProjectRepository) -> None:
    before, two = _on(clip), _tracks(clip)[1]
    images = [clip.videos.frame_image_id(_video(clip), number) for number in (8, 9)]
    committing.commit(clip, "with the second car")
    for branch in ("without", "with"):
        branches.create_branch(clip, branch)
    for image_id in images:
        branches.write_branch(clip, "without", image_id, [])
    committing.commit(clip, "no second car", branch="without")
    merging.merge(clip, "without")
    assert two not in _tracks(clip)
    for image_id in images:
        branches.write_branch(clip, "with", image_id, [_box("car", two, pose="new")])
    merging.merge(clip, "with", strategy="theirs")
    assert _on(clip) == before


def test_a_batch_that_turns_an_object_into_a_suggestion_keeps_its_track(clip: ProjectRepository) -> None:
    """The object is gone for a moment, in between the two halves of the batch."""
    before, two = _on(clip), _tracks(clip)[1]
    names = clip.images.filenames(clip.videos.images_for(_video(clip), [8, 9]).values()).values()
    suggested = AnnotationIn(label="car", bbox=[1, 1, 5, 5], track_id=two, confidence=0.5)
    turned = AnnotationBatch(
        annotations=dict.fromkeys(names, []), predictions=dict.fromkeys(names, [suggested])
    )
    save_batch(clip, turned)
    assert _on(clip) == before
    save_batch(clip, AnnotationBatch(annotations=dict.fromkeys(names, [])))
    assert two not in _tracks(clip)
