"""A ``#`` in the name of a picture, or of the folder the data is in, does not make a frame of a video of it."""

from __future__ import annotations

import uuid
import zipfile
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm import sdk
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.images import list_images
from visiofirm.core.frame_address import frame_address, is_frame, video_of_frame
from visiofirm.db.item_meta import items_by_name
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.imagedownloader import VFImageDownloader
from visiofirm.services import similarity
from visiofirm.services.preannotate import running

NAMES = ["a#b.png", "plain.png", "scan #1.png"]


def _project(tmp_path: Path, kind: SetupType) -> ProjectRepository:
    folder = tmp_path / "C# data" / f"Hash{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    (folder / "images").mkdir(parents=True, exist_ok=True)
    return made


@pytest.fixture
def pictures(tmp_path: Path) -> ProjectRepository:
    made = _project(tmp_path, SetupType.BOUNDING_BOX)
    for name in NAMES:
        Image.new("RGB", (8, 8)).save(made.images.path(name))
    made.images.add([(str(made.images.path(name)), 8, 8) for name in NAMES])
    return made


@pytest.fixture
def frames(tmp_path: Path) -> ProjectRepository:
    """A video of three frames, whose name has a ``#`` of its own."""
    made = _project(tmp_path, SetupType.VIDEO_DETECTION)
    video = made.videos.add(VideoRecord(0, str(made.videos_dir / "c#1.mp4"), "c#1.mp4", 1.0, 3.0, 3, 64, 48))
    assert video is not None
    made.videos.register_frames(video)
    return made


class _Asked:
    """A call of a tool that is about this project."""

    def __init__(self, repo: ProjectRepository) -> None:
        self._repo = repo

    def project(self, _args: object) -> ProjectRepository:
        return self._repo


class _Embedder:
    def images(self, pictures: list[object]) -> np.ndarray:
        return np.ones((len(pictures), 4), dtype=np.float32)


def test_the_address_of_a_frame() -> None:
    for video in ("clip.mp4", "/data/C# data/c#1.mp4"):
        address = frame_address(video, 12)
        assert address == f"{video}#12" and is_frame(address) and video_of_frame(address) == video
        assert not is_frame(video)
    for picture in (*NAMES, "/data/C#1/a.png", "#1.png"):
        assert not is_frame(picture)


def test_the_assistant_lists_it(pictures: ProjectRepository, frames: ProjectRepository) -> None:
    listed = list_images(_Asked(pictures), Arguments()).data
    assert [row["image"] for row in listed["images"]] == NAMES and listed["total_matching"] == 3
    assert list_images(_Asked(frames), Arguments()).data["images"] == []


def test_it_is_pre_annotated(pictures: ProjectRepository, frames: ProjectRepository) -> None:
    assert [Path(path).name for _, path in running.pending_images(pictures)] == NAMES
    assert [Path(path).name for _, path in running.scoped_images(pictures, ["a#b.png"])] == ["a#b.png"]
    assert running.pending_images(frames) == []
    with pytest.raises(ValidationFailed, match="Images not in project"):
        running.scoped_images(frames, ["c#1.mp4#0"])


def test_it_is_in_the_similarity_index(
    pictures: ProjectRepository, frames: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(similarity, "embedder", _Embedder)
    assert similarity.embed_project(pictures).embedded == 3
    assert similarity.embed_project(frames).embedded == 0


@pytest.mark.parametrize("wanted", [None, ["a#b.png"]])
def test_it_is_downloaded(pictures: ProjectRepository, tmp_path: Path, wanted: list[str] | None) -> None:
    made = VFImageDownloader(pictures, str(tmp_path / "out"), wanted).download()
    with zipfile.ZipFile(made) as archive:
        assert sorted(archive.namelist()) == (wanted or NAMES)


def test_the_sdk_takes_its_answers() -> None:
    assert sdk.Image.model_construct(id=7, filename="a#b.png")._item_id() == 7
    with pytest.raises(ValidationFailed, match="A frame has no answers"):
        sdk.Image.model_construct(id=7, filename="clip.mp4#7")._item_id()


def test_its_metadata_finds_it(pictures: ProjectRepository, frames: ProjectRepository) -> None:
    assert sorted(items_by_name(pictures.project_scope)) == NAMES
    assert list(items_by_name(frames.project_scope)) == ["c#1.mp4"]
