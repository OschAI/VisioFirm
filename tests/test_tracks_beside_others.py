"""A change of a whole track beside an import into its video, and beside the deletion of the video."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from in_between import between, refusals, tried
from sqlalchemy import func, select
from test_whole_tracks import OPS, Op, _on, _video, clip_in

from visiofirm.db.engine import connection, get_engine
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import video_track
from visiofirm.errors import Conflict, FramesChanged, NotFound, ValidationFailed
from visiofirm.services.imports.project import import_annotations

# Once a change has its tracks, and once it reads what is on them.
READS = ["SELECT video_track.id FROM video_track", "annotation.image_id"]
MOVED_ON = "Someone else"  # what a deadlock is told as


@pytest.fixture(autouse=True)
def _on_a_server() -> None:
    if get_engine().dialect.name != "postgresql":
        pytest.skip("SQLite has one writer at a time")


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    return clip_in(tmp_path)


@pytest.fixture
def boxes(tmp_path: Path) -> Path:
    """A car on frames 1 to 3 of the clip."""
    box = '<box frame="{}" xtl="1" ytl="1" xbr="9" ybr="9" outside="0"/>'
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "c.xml").write_text(
        "<annotations><meta><task><name>c.mp4</name></task></meta>"
        f'<track id="0" label="car">{"".join(map(box.format, (1, 2, 3)))}</track></annotations>',
        encoding="utf-8",
    )
    return folder


def _nobody_gave_way(results: tuple[object, object]) -> None:
    for refused in refusals([*results]):
        assert isinstance(refused, (FramesChanged, NotFound, ValidationFailed, Conflict)), refused
        assert MOVED_ON not in str(refused), refused


@pytest.mark.parametrize("change", OPS)
@pytest.mark.parametrize("read", READS)
@pytest.mark.parametrize("first", ["the change", "the import"])
def test_an_import(
    clip: ProjectRepository,
    boxes: Path,
    change: Op,
    read: str,
    first: str,
) -> None:
    theirs = ProjectRepository.open(clip.root)
    both = [tried(lambda: change(clip, None)), tried(lambda: import_annotations(theirs, boxes))]
    one, other = both if first == "the change" else reversed(both)
    results = between(one, read, other)
    _nobody_gave_way(results)
    assert 3 in results  # frames imported, whatever became of the change
    _on(clip)  # every object is on a track of its class


def _project(repo: ProjectRepository) -> None:
    repo.delete()


def _frames(repo: ProjectRepository) -> None:
    repo.images.delete(repo.videos.images_of(_video(repo), range(3, 12)).values())


@pytest.mark.parametrize("goes", [_project, _frames])
@pytest.mark.parametrize("change", OPS)
@pytest.mark.parametrize("read", READS)
def test_the_video_or_frames_of_it_go(
    clip: ProjectRepository,
    change: Op,
    read: str,
    goes: Callable[[ProjectRepository], None],
) -> None:
    theirs, video = ProjectRepository.open(clip.root), _video(clip)
    changed, gone = between(tried(lambda: change(clip, None)), read, tried(lambda: goes(theirs)))
    _nobody_gave_way((changed, gone))
    assert gone is None
    if goes is _frames:
        _on(clip)
        return
    with connection() as conn:
        of_video = select(func.count()).select_from(video_track).where(video_track.c.video_id == video)
        assert conn.execute(of_video).scalar_one() == 0
