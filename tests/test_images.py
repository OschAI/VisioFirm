"""The images of a project: which of those added are new, and what two people save of one at once."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import between

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType, VideoRecord
from visiofirm.schemas.labels import ItemMetaPatch, ItemsMetaIn
from visiofirm.services.media import deletion
from visiofirm.services.responses import metadata
from visiofirm.services.responses.items import item_ref


def _project(tmp_path: Path, preset: SetupType) -> ProjectRepository:
    folder = tmp_path / f"Images{uuid.uuid4().hex[:8]}"
    return ProjectRepository.create(folder, name=folder.name, setup_type=preset, org_id=ensure_organisation())


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    return _project(tmp_path, SetupType.BOUNDING_BOX)


def _entries(repo: ProjectRepository, *names: str) -> list[tuple[str, int, int]]:
    return [(repo.images.path(name), 64, 48) for name in names]


def test_adding_images_tells_which_are_new(repo: ProjectRepository) -> None:
    first, second = repo.images.path("a.png"), repo.images.path("b.png")
    assert repo.images.add(_entries(repo, "a.png")) == {first}
    assert repo.images.add(_entries(repo, "a.png", "b.png", "b.png")) == {second}
    assert repo.images.add(_entries(repo, "a.png", "b.png")) == set()
    assert repo.images.add([]) == set()
    assert [record.path for record in repo.images.all()] == [first, second]


def test_a_copied_server_deletes_no_picture_of_the_original(repo: ProjectRepository, tmp_path: Path) -> None:
    """The records name whole paths, so those of a copied data folder still lead to the pictures it was copied from."""
    original = Path(repo.images.path("a.png"))
    original.parent.mkdir(parents=True, exist_ok=True)
    original.write_bytes(b"picture")
    repo.images.add(_entries(repo, "a.png"))
    copied = ProjectRepository(repo.project_id, tmp_path / "copy" / repo.folder)

    assert deletion.delete_images(copied, [repo.images.named("a.png").image_id]) == ["a.png"]

    assert original.read_bytes() == b"picture"
    assert repo.images.all() == []


def test_a_picture_is_deleted_through_a_linked_projects_folder(
    repo: ProjectRepository, tmp_path: Path
) -> None:
    picture = Path(repo.images.path("a.png"))
    picture.parent.mkdir(parents=True, exist_ok=True)
    picture.write_bytes(b"picture")
    repo.images.add(_entries(repo, "a.png"))
    linked = tmp_path / "linked"
    linked.symlink_to(repo.root.parent, target_is_directory=True)

    deletion.delete_images(
        ProjectRepository(repo.project_id, linked / repo.folder), [repo.images.named("a.png").image_id]
    )

    assert not picture.exists()


# -------------------------------------------------------------------- metadata
def _patch(repo: ProjectRepository, item_id: int, **meta: str) -> None:
    metadata.patch_meta(repo, item_id, ItemMetaPatch.model_validate({"meta": meta}))


def _bulk(repo: ProjectRepository, filename: str, **meta: str) -> list[str]:
    """The names it did not find."""
    items = [{"filename": filename, "meta": meta}]
    return metadata.bulk_meta(repo, ItemsMetaIn.model_validate({"items": items})).missing


@pytest.mark.parametrize("bulk", [False, True])
def test_what_two_people_say_of_one_image_is_both_kept(repo: ProjectRepository, bulk: bool) -> None:
    repo.images.add(_entries(repo, "a.png"))
    item_id = repo.images.named("a.png").image_id

    def say(**meta: str) -> object:
        return _bulk(repo, "a.png", **meta) if bulk else _patch(repo, item_id, **meta)

    between(lambda: say(site="north"), "SELECT image.meta", lambda: say(device="phone"))
    assert item_ref(repo, item_id)[3] == {"site": "north", "device": "phone"}


@pytest.mark.parametrize("bulk", [False, True])
def test_what_two_people_say_of_one_video_is_both_kept(tmp_path: Path, bulk: bool) -> None:
    repo = _project(tmp_path, SetupType.VIDEO_DETECTION)
    path = str(repo.videos_dir / "clip.mp4")
    item_id = repo.videos.add(VideoRecord(None, path, "clip.mp4", 1.0, 5.0, 5, 64, 48))

    def say(**meta: str) -> object:
        return _bulk(repo, "clip.mp4", **meta) if bulk else _patch(repo, item_id, **meta)

    between(lambda: say(site="north"), "SELECT video.meta", lambda: say(device="phone"))
    assert item_ref(repo, item_id)[3] == {"site": "north", "device": "phone"}


def test_metadata_of_an_image_deleted_meanwhile_names_it_as_missing(repo: ProjectRepository) -> None:
    repo.images.add(_entries(repo, "a.png"))
    item_id = repo.images.named("a.png").image_id
    missing, _ = between(
        lambda: _bulk(repo, "a.png", site="north"),
        "SELECT video.id, video.name",
        lambda: deletion.delete_images(repo, [item_id]),
    )
    assert missing == ["a.png"]
