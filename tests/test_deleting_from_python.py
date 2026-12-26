"""Deleting a project from Python and on the command line: the project goes with its records, and nothing else does."""

from __future__ import annotations

import shutil
import time
import uuid
from argparse import Namespace
from pathlib import Path

import pytest
from conftest import ensure_organisation

from visiofirm.cli.arguments import UsedWrongly
from visiofirm.cli.projects import delete_project
from visiofirm.config import get_settings
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import Conflict, NotFound
from visiofirm.projects import VFProjects
from visiofirm.services import project_removal, project_settings
from visiofirm.services.media.placing import placing


def _project() -> ProjectRepository:
    root = get_settings().projects_dir / f"Gone{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        root, name=root.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    (root / "images").mkdir(parents=True, exist_ok=True)
    (root / "images" / "left.png").write_bytes(b"picture")
    repo.images.add([(str((root / "images" / "left.png").resolve()), 4, 4)])
    return repo


def _delete(name: str) -> bool:
    return VFProjects.delete_project(name, projects_folder=str(get_settings().projects_dir))


def test_the_records_go_with_the_files_and_the_name_is_free() -> None:
    repo = _project()
    assert _delete(repo.root.name) is True
    assert not repo.root.exists()
    with pytest.raises(NotFound):
        ProjectRepository.open(repo.root)
    assert _delete(repo.root.name) is False


@pytest.mark.parametrize("name", ["", "..", "/"])
def test_a_name_that_is_none_deletes_nothing(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    removed: list[object] = []
    monkeypatch.setattr(shutil, "rmtree", lambda path, **_: removed.append(path))
    monkeypatch.setattr(time, "sleep", lambda _: None)
    try:
        assert _delete(name) is False
    finally:
        assert not removed


def test_the_command_line_deletes_no_folder_elsewhere(tmp_path: Path) -> None:
    """A path whose last part is the name of a project is not that project."""
    repo = _project()
    other = tmp_path / repo.root.name
    other.mkdir()
    with pytest.raises(UsedWrongly):
        delete_project(Namespace(project=str(other), yes=True))
    assert other.is_dir()
    assert ProjectRepository.open(repo.root).project_id == repo.project_id
    assert delete_project(Namespace(project=repo.root.name, yes=True)) == 0
    assert not repo.root.exists()


def test_a_deletion_that_a_file_comes_in_during_leaves_the_name_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deletion says that the folder is still there; whoever put the file there takes both away."""
    repo = _project()
    name = repo.root.name
    source = tmp_path / "late.png"
    source.write_bytes(b"picture")
    remove = shutil.rmtree
    record = get_organisation_store().project_record(name)
    monkeypatch.setattr(project_settings, "require_owner", lambda *_: record)
    monkeypatch.setattr(project_removal, "ATTEMPTS", 1)  # the file comes once
    with pytest.raises(NotFound), placing(repo) as placed:

        def removed(path: Path, **how: object) -> None:
            remove(path, ignore_errors=True)
            repo.images_dir.mkdir(parents=True, exist_ok=True)
            placed.put(source, repo.images_dir / "late.png")

        monkeypatch.setattr(shutil, "rmtree", removed)
        with pytest.raises(Conflict):
            project_settings.delete(name, 1)
        monkeypatch.setattr(shutil, "rmtree", remove)
        with pytest.raises(NotFound):
            ProjectRepository.open(repo.root)
    assert not repo.root.exists()
    assert source.read_bytes() == b"picture"
