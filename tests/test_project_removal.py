"""Deleting a project: only the one of exactly that name, and only its own folder.

Nothing here removes a file: what would be removed, or have its rights changed, is noted.
"""

from __future__ import annotations

import argparse
import os
import shutil
import time
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm.cli.database import db_status
from visiofirm.config import get_settings
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import Conflict, NotFound, VisioFirmError
from visiofirm.projects import VFProjects, ensure_unique_project_name
from visiofirm.services import project_removal, project_settings
from visiofirm.services.project_names import alike, is_taken


@pytest.fixture
def root(tmp_path: Path) -> Path:
    ensure_organisation()
    return tmp_path / "projects"


@pytest.fixture
def cars(root: Path, tmp_path: Path) -> str:
    """The name of a project with a picture, below ``root``."""
    source = tmp_path / "source"
    source.mkdir()
    Image.new("RGB", (8, 8)).save(source / "a.png")
    name = f"Cars{uuid.uuid4().hex[:6]}"
    VFProjects.new_project(["car"], str(source), "Bounding Box", name, projects_folder=root)
    return name


@pytest.fixture(autouse=True)
def asked(monkeypatch: pytest.MonkeyPatch, cars: str) -> list[tuple[str, Path]]:
    """What the code wanted to remove or change on the disk; it is not done.

    From after ``cars`` is made: that takes its own journal away, which would stay for the next start to settle.
    """
    found: list[tuple[str, Path]] = []

    def noting(kind: str) -> object:
        return lambda path, *_args, **_options: found.append((kind, Path(path)))

    monkeypatch.setattr(shutil, "rmtree", noting("rmtree"))
    monkeypatch.setattr(os, "chmod", noting("chmod"))
    monkeypatch.setattr(os, "unlink", noting("unlink"))
    monkeypatch.setattr(project_removal, "ATTEMPTS", 1)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    return found


def _is_there(name: str) -> bool:
    return get_organisation_store().project_record(name) is not None


def _delete(name: str, folder: Path) -> bool:
    """Whether it was deleted; a refusal is none."""
    try:
        return VFProjects.delete_project(name, folder)
    except VisioFirmError:
        return False


@pytest.mark.parametrize(
    "name",
    [
        "../{}",
        "x/../{}",
        "/{}",
        "{}/",
        "./{}",
        "Мой {}",
        " {}",
        "{}\\",
        "sub/{}",
        "{lower}",
        "",
        ".",
        "..",
        "/",
    ],
)
def test_a_name_that_is_not_exactly_the_projects_deletes_nothing(
    name: str, cars: str, root: Path, asked: list[tuple[str, Path]]
) -> None:
    wanted = cars.lower() if name == "{lower}" else name.format(cars)
    assert _delete(wanted, root) is False
    assert asked == [] and _is_there(cars)


def test_a_folder_of_that_name_somewhere_else_is_not_the_projects(
    cars: str, root: Path, tmp_path: Path, asked: list[tuple[str, Path]]
) -> None:
    elsewhere = tmp_path / "datasets"
    (elsewhere / cars).mkdir(parents=True)
    with pytest.raises(VisioFirmError, match="somewhere else|not in"):
        VFProjects.delete_project(cars, elsewhere)
    assert asked == [] and _is_there(cars)


def test_nor_is_one_beside_the_servers_projects(cars: str, asked: list[tuple[str, Path]]) -> None:
    """Made by a script in a folder of its own, and asked for among the server's."""
    beside = get_settings().projects_dir / cars
    beside.mkdir(parents=True)
    with pytest.raises(VisioFirmError):
        VFProjects.delete_project(cars, get_settings().projects_dir)
    assert asked == [] and _is_there(cars)


def test_a_folder_without_a_project_is_left_and_said(root: Path, asked: list[tuple[str, Path]]) -> None:
    (root / "Family").mkdir(parents=True)
    with pytest.raises(VisioFirmError, match="visiofirm db status"):
        VFProjects.delete_project("Family", root)
    assert asked == []


def test_a_file_in_the_place_of_the_folder_is_refused(
    cars: str, root: Path, asked: list[tuple[str, Path]]
) -> None:
    (root / cars).rename(root / "kept")
    (root / cars).write_text("not a folder")
    with pytest.raises(VisioFirmError):
        VFProjects.delete_project(cars, root)
    assert asked == [] and _is_there(cars)


def test_of_a_link_only_the_link_goes(
    cars: str, root: Path, tmp_path: Path, asked: list[tuple[str, Path]]
) -> None:
    real = (root / cars).rename(tmp_path / "big disk")
    (root / cars).symlink_to(real, target_is_directory=True)
    # The recorder leaves the link where it is, which is then said.
    _delete(cars, root)
    assert asked == [("unlink", root.resolve() / cars)] and not _is_there(cars)


def test_its_own_folder_goes(cars: str, root: Path, asked: list[tuple[str, Path]]) -> None:
    _delete(cars, root)
    assert asked == [("rmtree", root.resolve() / cars)] and not _is_there(cars)


def test_the_projects_folder_may_be_a_link_itself(
    cars: str, root: Path, tmp_path: Path, asked: list[tuple[str, Path]]
) -> None:
    (tmp_path / "short").symlink_to(root, target_is_directory=True)
    _delete(cars, tmp_path / "short")
    assert asked == [("rmtree", root.resolve() / cars)] and not _is_there(cars)


# ------------------------------------------------------------------ the service
@pytest.fixture
def mine() -> tuple[ProjectRepository, int]:
    """A project of the server's, and who owns it."""
    org = ensure_organisation()
    owner = next(one for one in get_organisation_store().members(org) if str(one.role) == "owner")
    folder = get_settings().projects_dir / f"Served_{uuid.uuid4().hex[:6]}"
    made = ProjectRepository.create(folder, name="Served", setup_type=SetupType.BOUNDING_BOX, org_id=org)
    return made, owner.user_id


def test_the_service_takes_exact_names_too(
    mine: tuple[ProjectRepository, int], asked: list[tuple[str, Path]]
) -> None:
    repo, owner = mine
    for name in (f"../{repo.folder}", repo.folder.replace("_", " "), f"Мой {repo.folder}"):
        with pytest.raises(NotFound):
            project_settings.delete(name, owner)
    assert asked == [] and _is_there(repo.folder)


def test_the_service_does_not_follow_a_link_to_another_project(
    mine: tuple[ProjectRepository, int], asked: list[tuple[str, Path]]
) -> None:
    repo, owner = mine
    other = repo.root.with_name(f"{repo.folder}_other")
    repo.root.rename(other)
    repo.root.symlink_to(other, target_is_directory=True)
    with pytest.raises(VisioFirmError):  # who may open a project is asked of what the link leads to
        project_settings.delete(repo.folder, owner)
    assert asked == [] and _is_there(repo.folder)


# ----------------------------------------------- names that are one folder on some disks
def _served(name: str, *, picture: bool = False) -> ProjectRepository:
    """A project in the server's folder, by the way that checks no name."""
    root = get_settings().projects_dir / name
    made = ProjectRepository.create(
        root, name=name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    if picture:
        made.images_dir.mkdir(exist_ok=True)
        Image.new("RGB", (8, 8)).save(made.images_dir / "a.png")
        made.images.add([(str(made.images.path("a.png")), 8, 8)])
    return made


def _one_folder(one: ProjectRepository, other: ProjectRepository) -> None:
    if not one.root.exists() or not one.root.samefile(other.root):
        pytest.skip("this disk tells the two names apart")


@pytest.mark.parametrize("spellings", [("Bikes{}", "bikes{}"), ("Vélo{}", "Ve\u0301lo{}")])
def test_an_empty_project_does_not_take_the_folder_of_its_namesake(
    spellings: tuple[str, str], asked: list[tuple[str, Path]]
) -> None:
    number = uuid.uuid4().hex[:6]
    full = _served(spellings[0].format(number), picture=True)
    empty = _served(spellings[1].format(number))
    _one_folder(empty, full)
    VFProjects.delete_project(empty.folder, get_settings().projects_dir)
    assert asked == [] and not _is_there(empty.folder) and _is_there(full.folder)


def test_nor_does_one_with_pictures_in_the_same_folder(asked: list[tuple[str, Path]]) -> None:
    number = uuid.uuid4().hex[:6]
    one, other = _served(f"Bikes{number}", picture=True), _served(f"bikes{number}", picture=True)
    _one_folder(one, other)
    for name, namesake in ((one.folder, other.folder), (other.folder, one.folder)):
        with pytest.raises(VisioFirmError, match=namesake):
            VFProjects.delete_project(name, get_settings().projects_dir)
    assert asked == [] and _is_there(one.folder) and _is_there(other.folder)


def test_files_that_no_record_knows_are_not_taken_for_the_projects(asked: list[tuple[str, Path]]) -> None:
    name = f"Left{uuid.uuid4().hex[:6]}"
    (get_settings().projects_dir / name / "images").mkdir(parents=True)
    empty = _served(name)
    (empty.root / "images" / "whose.png").write_bytes(b"?")
    with pytest.raises(VisioFirmError, match="holds files"):
        VFProjects.delete_project(empty.folder, get_settings().projects_dir)
    assert asked == [] and _is_there(empty.folder)


def test_files_put_in_the_folder_that_was_made_for_it_are(asked: list[tuple[str, Path]]) -> None:
    """An import under way has placed them, and not recorded them yet."""
    empty = _served(f"Busy{uuid.uuid4().hex[:6]}")
    (empty.root / "images").mkdir()
    (empty.root / "images" / "coming.png").write_bytes(b"?")
    _delete(empty.folder, get_settings().projects_dir)
    assert asked == [("rmtree", empty.root.resolve())] and not _is_there(empty.folder)


def test_an_empty_folder_goes_with_what_the_server_keeps_in_it(asked: list[tuple[str, Path]]) -> None:
    name = f"Old{uuid.uuid4().hex[:6]}"
    (get_settings().projects_dir / name / "thumbnails").mkdir(parents=True)
    empty = _served(name)
    for kept in ("thumbnails/7.webp", "config.db.imported", ".DS_Store"):
        (empty.root / kept).write_bytes(b"")
    _delete(empty.folder, get_settings().projects_dir)
    assert asked == [("rmtree", empty.root.resolve())] and not _is_there(empty.folder)


@pytest.mark.parametrize("spellings", [("Boats{}", "boats{}"), ("Vélos{}", "Ve\u0301los{}")])
def test_a_name_that_differs_by_case_or_accent_only_is_taken(
    spellings: tuple[str, str], root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """On every system, for a server can be moved to another."""
    number = uuid.uuid4().hex[:6]
    first, second = (one.format(number) for one in spellings)
    _served(first)
    assert is_taken(tmp_path / "nothing here")(second)
    if second.isascii():
        assert ensure_unique_project_name(second, root) == f"{second}_1"
    assert (first, second) not in alike()
    _served(second)
    assert tuple(sorted((first, second))) in alike()
    db_status(argparse.Namespace())
    said = " ".join(capsys.readouterr())
    assert first in said and second in said


# --------------------------------------------------------- a folder that stays
def test_a_folder_that_stays_is_said_with_its_reason_and_the_project_is_gone(
    mine: tuple[ProjectRepository, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, owner = mine
    sent: list[str] = []
    monkeypatch.setattr(project_settings.events, "emit", lambda event, **_details: sent.append(event))

    def refused(path: Path, onerror: Callable[..., object]) -> None:
        reason = PermissionError(13, "Permission denied", str(path / "images"))
        onerror(os.rmdir, str(path / "images"), (PermissionError, reason, None))

    monkeypatch.setattr(shutil, "rmtree", refused)
    with pytest.raises(Conflict, match=r"Permission denied.*images") as said:
        project_settings.delete(repo.folder, owner)
    assert "in use" not in said.value.detail
    assert sent == ["project.deleted"] and not _is_there(repo.folder)
