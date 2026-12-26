"""A video, or its project, goes while its frames are registered or one of them is made."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import between, tried
from sqlalchemy import func, select

from visiofirm.db import media
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import frame, image
from visiofirm.db.videos import Videos
from visiofirm.domain import SetupType, VideoRecord
from visiofirm.errors import NotFound

PATH = "/nowhere/c.mp4"


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    folder = tmp_path / f"Frames{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    made.videos.add(VideoRecord(0, PATH, "c.mp4", 1.0, 5.0, 5, 64, 48))
    return made


def _left(repo: ProjectRepository) -> tuple[int, int]:
    """The images of the project, and frames of no video."""
    with connection() as conn:
        images = select(func.count()).select_from(image).where(image.c.project_id == repo.project_id)
        return conn.execute(images).scalar_one(), conn.execute(
            select(func.count()).select_from(frame).where(frame.c.video_id.not_in(select(frame.c.video_id)))
        ).scalar_one()


def _registers(videos: Videos, video_id: int) -> object:
    return videos.register_frames(video_id)


def _makes_one(videos: Videos, video_id: int) -> object:
    return videos.frame_image_id(video_id, 3)


@pytest.mark.parametrize("gone", ["video", "project"])
@pytest.mark.parametrize("write", [_registers, _makes_one])
@pytest.mark.parametrize("read", ["FROM video WHERE", "INSERT INTO image", "FROM image WHERE"])
def test_it_is_a_404_or_was_first(
    repo: ProjectRepository, write: Callable[[Videos, int], object], gone: str, read: str
) -> None:
    [video] = repo.videos.all()
    theirs = ProjectRepository.open(repo.root)

    def goes() -> None:
        if gone == "project":
            theirs.delete()
        else:
            assert media.withdraw(theirs.project_scope, PATH, clip=True)

    done, _ = between(tried(lambda: write(repo.videos, video.video_id)), read, goes)
    # Whoever was first is through; the other then finds nothing, and leaves nothing.
    assert isinstance(done, (int, NotFound)), repr(done)
    if gone == "project" or isinstance(done, NotFound):
        assert _left(repo) == (0, 0)
    with pytest.raises(NotFound):
        write(repo.videos, video.video_id)
    assert repo.videos.all() == []
