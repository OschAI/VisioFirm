"""Many frames of a video saved at once: as each alone would be, in a few statements, and up to so many."""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import Connection, event
from test_whole_tracks import OPS, _box, _pose, _tracks, _video, clip_in

from visiofirm.core.fields import AttributeDef
from visiofirm.db.engine import get_engine
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import VideoRecord
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.schemas.classes import ClassSchemaIn
from visiofirm.schemas.tracks import (
    MAX_SAVED_FRAMES,
    TrackPutBack,
    TrackUpdate,
    TrackValues,
    VideoSave,
)
from visiofirm.services import class_schema, video_tracks
from visiofirm.services.annotating import saving_many

Clip = ProjectRepository


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    return clip_in(tmp_path)


def _statements(run: Callable[[], object]) -> int:
    ran = 0

    def count(_conn: Connection, *_rest: object) -> None:
        nonlocal ran
        ran += 1

    event.listen(get_engine(), "after_cursor_execute", count)
    try:
        run()
    finally:
        event.remove(get_engine(), "after_cursor_execute", count)
    return ran


def _long(repo: Clip, frames: int) -> tuple[int, int]:
    """Another video of so many frames, and a track on it."""
    path = str(repo.images.path(f"long{frames}.mp4"))
    video = repo.videos.add(VideoRecord(0, path, f"long{frames}.mp4", 1.0, 5.0, frames, 64, 48))
    assert video is not None
    return video, repo.tracks.create(video, "car").track_id


def test_as_many_statements_for_many_frames_as_for_a_few(clip: Clip) -> None:
    def ran(frames: int) -> list[int]:
        video, track = _long(clip, frames)
        sent = {n: [_box("car", track, plate="A", pose=str(n))] for n in range(frames)}
        save = partial(saving_many.save_frames, clip, video, sent, seen={}, user_id=None)
        relabel = partial(video_tracks.update_track, clip, track, TrackUpdate(label="bus"))
        return [_statements(save), _statements(save), _statements(relabel)]

    assert ran(5) == ran(300)


def test_the_last_frame_says_what_a_track_has(clip: Clip) -> None:
    one, two, _ = _tracks(clip)
    frames = {2: [_box("car", one, plate="X", colour="red")], 3: [_box("car", one, plate="Y")]}
    saving_many.save_frames(clip, _video(clip), frames, seen={}, user_id=None, draft=True)
    assert json.loads(clip.tracks.get(one).attributes or "") == {"plate": "Y", "colour": "red"}
    assert json.loads(clip.tracks.get(two).attributes or "") == {"plate": "B"}


def test_what_may_stay_on_its_frame_may_not_go_on_another(clip: Clip) -> None:
    """The class of the bus is gone: its boxes stay where they are."""
    video, bus = _video(clip), _tracks(clip)[2]
    van = [_box("van", bus)]
    old = {n: clip.annotations.of_image(clip.videos.frame_image_id(video, n)) for n in (0, 1)}
    image = clip.videos.frame_image_id(video, 0)
    clip.annotations.replace(image, van, user_id=None, mark_reviewed=False)  # as older versions stored some
    saving_many.save_frames(clip, video, {0: van, 1: old[1]}, seen={}, user_id=None, draft=True)
    with pytest.raises(ValidationFailed, match="van"):
        saving_many.save_frames(clip, video, {0: van, 1: van}, seen={}, user_id=None, draft=True)
    with pytest.raises(ValidationFailed, match="once on a frame"):
        saving_many.save_frames(clip, video, {0: van, 1: [*old[1], *old[1]]}, seen={}, user_id=None)


def test_an_approval_needs_each_required_value(clip: Clip) -> None:
    needed = [AttributeDef(key="plate", type="text", scope="track", required=True)]
    class_schema.set_class_schema(clip, "bus", ClassSchemaIn(attributes=needed))
    bus = _tracks(clip)[2]
    frames = {n: [_box("bus", bus)] for n in (3, 4)}
    with pytest.raises(ValidationFailed, match="plate"):
        saving_many.save_frames(clip, _video(clip), frames, seen={}, user_id=None)
    frames[4] = [_box("bus", bus, plate="Z")]
    saving_many.save_frames(clip, _video(clip), frames, seen={}, user_id=None)


# ---------------------------------------------------------------- what is refused
def _sent(frames: int = 1, tracks: list[dict[str, object]] | None = None, on: int | None = None) -> VideoSave:
    drawn = [{"label": "car", "bbox": [1, 1, 5, 5], "track_id": on}]
    return VideoSave.model_validate(
        {"frames": {n: {"annotations": drawn} for n in range(frames)}, "tracks": tracks or []}
    )


def test_one_save_holds_so_many_frames() -> None:
    _sent(MAX_SAVED_FRAMES)
    with pytest.raises(ValidationError, match=f"1 to {MAX_SAVED_FRAMES} frames, not {MAX_SAVED_FRAMES + 1}"):
        _sent(MAX_SAVED_FRAMES + 1)
    with pytest.raises(ValidationError, match="frames, not 0"):
        _sent(0)


def test_a_track_is_sent_once_and_a_new_one_with_an_object() -> None:
    new = {"id": 7, "label": "car"}
    _sent(tracks=[new], on=7)
    with pytest.raises(ValidationError, match="track 7 more than once"):
        _sent(tracks=[new, new], on=7)
    with pytest.raises(ValidationError, match="no object is on it"):
        _sent(tracks=[new], on=8)
    _sent(tracks=[{**new, "was": {"label": "car"}}], on=8)


def test_a_track_of_another_video_is_not_put_back(clip: Clip) -> None:
    _, theirs = _long(clip, 5)
    was = TrackValues(label="car")
    wanted = TrackPutBack(id=theirs, label="car", attributes={"plate": "C"}, was=was)
    with pytest.raises(Conflict, match="changed the track"):
        saving_many.save_frames(
            clip, _video(clip), {7: []}, seen={}, tracks=[wanted], user_id=None, draft=True
        )
    assert clip.tracks.get(theirs).attributes is None


@pytest.mark.parametrize("change", [*OPS, _pose])
def test_objects_of_an_archived_task_stay(clip: Clip, change: Callable[..., object]) -> None:
    """Deleting refused that; so does all else that changes the objects of a whole track."""
    before = [clip.annotations.rows(i) for i in clip.videos.images_of(_video(clip), range(12)).values()]
    first = clip.tasks.current()
    second = clip.for_task(clip.tasks.add("second", name="Second", type_key=first.type_key))
    second.classes.add(["car", "bus"])
    pose = AttributeDef(key="pose", type="text", scope="frame")
    class_schema.set_class_schema(second, "car", ClassSchemaIn(attributes=[pose]))
    clip.tasks.archive(first.key)
    with pytest.raises(Conflict, match="archived task"):
        change(clip, None)
    assert before == [
        clip.annotations.rows(i) for i in clip.videos.images_of(_video(clip), range(12)).values()
    ]
