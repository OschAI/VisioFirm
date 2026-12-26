"""Frames, then tracks: whoever changes a track has every frame it writes to before the track."""

from __future__ import annotations

from collections.abc import Callable, Collection
from pathlib import Path

import pytest
from in_between import between, tried
from sqlalchemy import Connection
from test_whole_tracks import _box, _tracks, _video, clip_in

from visiofirm.db.engine import get_engine
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.scope import ProjectScope
from visiofirm.errors import FramesChanged, NotFound
from visiofirm.schemas.tracks import TrackAttributeSet, TrackUpdate
from visiofirm.services import runs, video_tracks, whole_tracks
from visiofirm.services.annotating import proposals, saving
from visiofirm.services.tracking import running

NEW = 11  # a frame that the video has no row of yet


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    return clip_in(tmp_path)


def _merge(repo: ProjectRepository) -> object:
    return whole_tracks.merge_tracks(repo, _tracks(repo)[0], _tracks(repo)[1])


def _link(repo: ProjectRepository) -> object:
    """The merge of a tracking run, which joins two tracks that its keyframes show to be one."""
    return repo.tracks.merge(_tracks(repo)[0], _tracks(repo)[1])


def _split(repo: ProjectRepository) -> object:
    return whole_tracks.split_track(repo, _tracks(repo)[1], 9, user_id=None)


def _delete(repo: ProjectRepository) -> object:
    return whole_tracks.delete_track(repo, _tracks(repo)[1])


def _reclass(repo: ProjectRepository) -> object:
    return video_tracks.update_track(repo, _tracks(repo)[1], TrackUpdate(label="bus"))


def _value(repo: ProjectRepository) -> object:
    body = TrackAttributeSet(key="pose", value="half", from_frame=8, until="end")
    return video_tracks.set_track_attribute(repo, _tracks(repo)[1], body)


@pytest.mark.parametrize("change", [_merge, _link, _split, _delete, _reclass, _value])
@pytest.mark.parametrize(
    "read", ["SELECT video_track.id FROM video_track", "FROM image", "annotation.image_id"]
)
def test_a_save_of_a_new_frame_beside_a_change_of_its_track_locks_nobody_out(
    clip: ProjectRepository,
    change: Callable[[ProjectRepository], object],
    read: str,
) -> None:
    """The change could not hold a frame that was not there. It must not ask for it once it has the track."""
    if get_engine().dialect.name != "postgresql":
        pytest.skip("SQLite has one writer at a time")
    kept = _tracks(clip)[1]
    save = tried(
        lambda: saving.save_frame(clip, _video(clip), NEW, [_box("car", kept)], user_id=None, draft=True)
    )
    for refused in between(tried(lambda: change(clip)), read, save):
        if isinstance(refused, Exception):
            assert isinstance(refused, (FramesChanged, NotFound)) or "another class" in str(refused), refused
    for group in clip.videos.annotations(_video(clip)).values():
        for one in group:
            assert one.track_id is not None and clip.tracks.get(one.track_id).label == one.label


def test_a_tracking_run_has_every_frame_of_its_span_at_once(
    clip: ProjectRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What another run proposed just before is taken away too, on a frame before those that this one writes to."""
    video, track = _video(clip), _tracks(clip)[1]
    images = clip.videos.images_for(video, range(2, 8))
    asked: list[set[int]] = []
    hold = ProjectScope.hold_images

    def after_another_run(scope: ProjectScope, conn: Connection, image_ids: Collection[int]) -> list[int]:
        asked.append(set(image_ids))
        if len(asked) == 1:
            proposals.put_predictions(clip, images[2], [_box("car", track, confidence=0.5)])
            del asked[1:]
        return hold(scope, conn, image_ids)

    monkeypatch.setattr(ProjectScope, "hold_images", after_another_run)
    found = {number: [_box("car", track, confidence=0.5)] for number in (6, 7)}
    made = runs.create_run(clip, kind="track", model="m").id
    running.store(clip, video, found, "tracker:m", (2, 7), {"car"}, run_id=made)
    assert all(later <= asked[0] for later in asked)
    assert sorted(clip.videos.annotations(video)) == [0, 1, 2, 3, 4, 6, 7, 8, 9]  # those of people stay
    assert not any(a.is_prediction for a in clip.annotations.of_image(images[2]))
