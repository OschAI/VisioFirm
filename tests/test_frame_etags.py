"""Two people on one frame of a video: a save whose sender has not seen what is there by now is refused."""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import ensure_organisation
from fastapi import Response
from in_between import between, race, refusals, tried
from sqlalchemy import event

from visiofirm.api.v1.videos import list_videos, save_frame_annotations, video_annotations
from visiofirm.db.engine import get_engine
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import NotFound, PreconditionFailed
from visiofirm.schemas.annotations import AnnotationIn, AnnotationSave
from visiofirm.services.annotating import saving
from visiofirm.services.etags import etag

FRAMES = 6


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    folder = tmp_path / f"Tags{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    made.classes.add(["car"])
    record = VideoRecord(0, str(made.videos_dir / "c.mp4"), "c.mp4", 1.0, 5.0, FRAMES, 64, 48)
    assert made.videos.add(record) is not None
    return made


def _video(repo: ProjectRepository) -> int:
    return repo.videos.all()[0].video_id


def _box(x: float) -> Annotation:
    return Annotation("car", AnnotationKind.RECT, box=BBox(x, 1, 5, 5))


def _save(repo: ProjectRepository, frame: int, tag: str | None, *boxes: float) -> tuple[int, str]:
    return saving.save_frame(repo, _video(repo), frame, list(map(_box, boxes)), user_id=None, if_match=tag)


def _boxes(repo: ProjectRepository, frame: int) -> list[float]:
    found = repo.videos.annotations(_video(repo)).get(frame, [])
    return sorted(a.box.x for a in found if a.box is not None)


def _tag(repo: ProjectRepository, frame: int) -> str:
    """What a page has for a frame: its own tag, or the one of every frame without annotations."""
    [video] = list_videos(repo.folder, None, repo)
    frames = video_annotations(repo.folder, video.id, None, repo)
    tag = frames[frame].etag if frame in frames else video.empty_frame_etag
    assert tag is not None
    return tag


@pytest.mark.parametrize("before", [(), (1.0,)], ids=["nothing", "a box"])
def test_two_saves_at_once_of_what_both_have_seen(clip: ProjectRepository, before: tuple[float, ...]) -> None:
    """Whichever is second is refused: it would delete the box of the first."""
    for frame in range(1, FRAMES):
        _save(clip, frame, None, *before)
        tag = _tag(clip, frame)
        saves = [tried(lambda x=x, n=frame, t=tag: _save(clip, n, t, *before, x)) for x in (20.0, 30.0)]
        if frame == 1:
            done = list(between(saves[0], "FROM annotation", saves[1]))
        else:
            done = race(*saves)
        [refused] = refusals(done)
        assert isinstance(refused, PreconditionFailed) and refused.context["current_etag"] == _tag(
            clip, frame
        )
        assert _boxes(clip, frame) in ([*before, 20.0], [*before, 30.0])


def test_a_save_without_a_tag_replaces_as_before(clip: ProjectRepository) -> None:
    _save(clip, 1, None, 1.0)
    _save(clip, 1, None, 2.0)
    assert _boxes(clip, 1) == [2.0]


def test_the_tag_of_a_save_is_good_for_the_next(clip: ProjectRepository) -> None:
    empty = _tag(clip, 1)
    saved, first = _save(clip, 1, empty, 1.0)
    assert saved == 1 and first == _tag(clip, 1)
    _, second = _save(clip, 1, first, 1.0, 2.0)
    with pytest.raises(PreconditionFailed):
        _save(clip, 1, first, 3.0)
    _, last = _save(clip, 1, second)
    assert last == empty == _tag(clip, 1)


def test_the_tags_of_a_video_are_those_of_its_images_and_cost_no_query_each(clip: ProjectRepository) -> None:
    for frame in range(FRAMES):
        _save(clip, frame, None, 1.0, frame + 2.0)
    asked: list[object] = []
    video = _video(clip)

    def ask(*statement: object) -> None:
        asked.append(statement)

    def reads() -> int:
        asked.clear()
        event.listen(get_engine(), "before_cursor_execute", ask)
        try:
            found = video_annotations(clip.folder, video, None, clip)
        finally:
            event.remove(get_engine(), "before_cursor_execute", ask)
        number = len(asked)
        assert {n: frame.etag for n, frame in found.items()} == {
            n: etag(clip, clip.videos.frame_image_id(video, n)) for n in found
        }
        return number

    many = reads()
    for frame in range(1, FRAMES):
        _save(clip, frame, None)
    assert reads() == many


def test_a_stale_save_is_told_so_when_its_track_was_merged_away(clip: ProjectRepository) -> None:
    """The page reads the frame again on that answer only; without a tag, or with the present one, the track is named."""
    one, two = (clip.tracks.create(_video(clip), "car").track_id for _ in range(2))
    sent = [AnnotationIn(label="car", bbox=[1, 1, 5, 5], track_id=one)]

    def save(tag: str | None) -> object:
        body = AnnotationSave(annotations=sent)
        return save_frame_annotations(
            clip.folder, _video(clip), 1, body, SimpleNamespace(id=None), clip, Response(), tag
        )

    save(None)
    seen = _tag(clip, 1)
    clip.tracks.merge(one, two)
    with pytest.raises(PreconditionFailed):
        save(seen)
    for tag in (None, _tag(clip, 1)):
        with pytest.raises(NotFound, match="Track not found"):
            save(tag)
