"""``annotations.saved`` of a video's frames: one for each save, as for an image, and none for one refused."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from conftest import ensure_organisation

from visiofirm import events
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import FramesChanged, PreconditionFailed
from visiofirm.services.annotating import saving, saving_many

BOX = Annotation("car", AnnotationKind.RECT, box=BBox(1, 1, 5, 5))


@pytest.fixture
def clip(tmp_path: Path) -> tuple[ProjectRepository, int]:
    folder = tmp_path / f"Told{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    made.classes.add(["car"])
    video_id = made.videos.add(VideoRecord(0, str(made.images.path("c.mp4")), "c.mp4", 1.0, 5.0, 12, 64, 48))
    assert video_id is not None
    return made, video_id


@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []

    def hear(event: events.Event) -> None:
        found.append({"target": event.target, **event.details})

    monkeypatch.setattr(events, "_subscribers", [("annotations.saved", hear)])
    return found


@pytest.mark.parametrize("draft", [False, True])
def test_a_saved_frame_is_told(clip, heard, draft: bool) -> None:
    repo, video_id = clip
    saving.save_frame(repo, video_id, 3, [BOX], user_id=None, draft=draft)
    image = str(repo.videos.frame_image_id(video_id, 3))
    alone = {"target": image, "video_id": video_id, "frame_number": 3, "count": 1, "reviewed": not draft}
    assert heard == [alone]
    with pytest.raises(PreconditionFailed):
        saving.save_frame(repo, video_id, 3, [], user_id=None, if_match='"other"')
    assert len(heard) == 1
    saving_many.save_frames(repo, video_id, {3: [BOX]}, seen={}, user_id=None, draft=draft)
    assert heard == [alone, {**alone, "goes_on": True} if draft else alone]


def test_a_draft_says_that_it_goes_on_from_the_last_until_the_frame_is_approved(clip, heard) -> None:
    repo, video_id = clip

    def save(frame: int, *, draft: bool = True) -> bool:
        saving.save_frame(repo, video_id, frame, [BOX], user_id=None, draft=draft)
        return heard[-1].get("goes_on") is True

    assert [save(1), save(1), save(2), save(1)] == [False, True, False, True]
    assert [save(1, draft=False), save(1), save(1)] == [False, False, True]
    saving_many.save_frames(repo, video_id, {1: [BOX], 2: [BOX]}, seen={}, user_id=None)
    assert [save(1), save(2)] == [False, False]
    saving_many.save_frames(repo, video_id, {1: [BOX], 2: [BOX]}, seen={}, user_id=None, draft=True)
    assert [save(1), save(2)] == [False, False]


def test_frames_saved_together_are_told_once(clip, heard) -> None:
    repo, video_id = clip
    frames = {4: [BOX], 2: [], 9: [BOX]}
    saving_many.save_frames(repo, video_id, frames, seen={}, user_id=None)
    told = {"target": str(video_id), "video_id": video_id, "count": 2, "reviewed": True}
    assert heard == [{**told, "frames": {"count": 3, "first": 2, "last": 9, "numbers": [2, 4, 9]}}]
    with pytest.raises(FramesChanged):
        saving_many.save_frames(repo, video_id, frames, seen={4: '"other"'}, user_id=None)
    assert len(heard) == 1


def test_many_frames_are_told_by_their_range(clip, heard, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, video_id = clip
    monkeypatch.setattr(saving, "NAMED_FRAMES", 2)
    saving_many.save_frames(repo, video_id, {5: [], 1: [], 7: [BOX]}, seen={}, user_id=None, draft=True)
    [told] = heard
    assert told["frames"] == {"count": 3, "first": 1, "last": 7} and told["reviewed"] is False
