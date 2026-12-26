"""``VFProjects`` from a script: what it answers, and that it touches nothing but what it was asked to."""

from __future__ import annotations

import io
import os
import shutil
import tarfile
import uuid
import zipfile
from pathlib import Path

import pytest
from conftest import ensure_organisation
from PIL import Image

from visiofirm import projects
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import ValidationFailed
from visiofirm.projects import VFProjects, extract_archive


@pytest.fixture
def pictures(tmp_path: Path) -> Path:
    ensure_organisation()
    folder = tmp_path / "pictures"
    folder.mkdir()
    for name in ("a.png", "b.png"):
        Image.new("RGB", (20, 10)).save(folder / name)
    return folder


@pytest.fixture
def root(tmp_path: Path) -> str:
    return str(tmp_path / "projects")


def _name() -> str:
    return f"Script{uuid.uuid4().hex[:8]}"


def test_a_project_is_made_listed_and_described(pictures: Path, root: str) -> None:
    name = _name()
    made = VFProjects.new_project(["car", "bus"], str(pictures), "Bounding Box", name, "Two", root)
    assert isinstance(made, ProjectRepository) and made.folder == name
    [listed] = [one for one in VFProjects.list(root) if one["name"] == name]
    assert listed["creation_date"]
    assert {**listed, "creation_date": None} == {
        "name": name,
        "title": name,
        "path": str(Path(root) / name),
        "creation_date": None,
        "setup_type": "Bounding Box",
    }
    assert VFProjects.add_classes_to_project(name, ["van"], root) is True
    assert VFProjects.get_project_overview(name, root) == {
        "name": name,
        "description": "Two",
        "setup_type": "Bounding Box",
        "classes": ["car", "bus", "van"],
        "total_images": 2,
        "annotated_images": 0,
        "non_annotated_images": 2,
        "class_distribution": {},
        "annotations_per_image": [0, 0],
    }
    assert VFProjects.require_project(name, root).project_id == made.project_id


def test_a_name_nobody_has(root: str) -> None:
    ensure_organisation()
    assert VFProjects.get_project("Nobody", root) is None
    assert VFProjects.get_project_overview("Nobody", root) == {"error": "Project not found"}
    with pytest.raises(ValueError, match="Project 'Nobody' not found"):
        VFProjects.require_project("Nobody", root)
    with pytest.raises(ValueError, match="Project 'Nobody' not found"):
        VFProjects.add_classes_to_project("Nobody", ["car"], root)


@pytest.mark.parametrize(
    ("classes", "data", "kind", "said"),
    [
        ([], ".", "Bounding Box", "classes must be a non-empty list"),
        (None, ".", "Bounding Box", "classes must be a non-empty list"),
        (("car",), ".", "Bounding Box", "classes must be a list"),
        (["car"], None, "Bounding Box", "data is required"),
        (["car"], ".", None, "setup_type is required"),
        (["car"], ".", "Boxes", "Unsupported setup_type: Boxes"),
        (["car"], "/nowhere/at/all", "Bounding Box", "Data path does not exist"),
    ],
)
def test_what_is_refused(classes, data, kind, said: str, root: str) -> None:
    with pytest.raises(ValueError, match=said):
        VFProjects.new_project(classes, data, kind, projects_folder=root)


@pytest.mark.parametrize("ending", [".zip", ".tar", ".tgz"])
def test_an_archive_is_unpacked(pictures: Path, tmp_path: Path, ending: str) -> None:
    archive = _packed(pictures, tmp_path / f"pictures{ending}")
    extract_archive(str(archive), str(tmp_path / "out"))
    assert sorted(path.name for path in (tmp_path / "out" / "pictures").iterdir()) == ["a.png", "b.png"]
    assert archive.exists()


def _packed(pictures: Path, archive: Path) -> Path:
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive, "w") as bundle:
            for picture in pictures.iterdir():
                bundle.write(picture, f"pictures/{picture.name}")
        return archive
    with tarfile.open(archive, "w" if archive.suffix == ".tar" else "w:gz") as made:
        made.add(pictures, "pictures")
    return archive


def test_a_tar_gz_is_unpacked_too(pictures: Path, tmp_path: Path) -> None:
    archive = _packed(pictures, tmp_path / "pictures.tar.gz")
    extract_archive(str(archive), str(tmp_path / "out"))
    assert sorted(path.name for path in (tmp_path / "out" / "pictures").iterdir()) == ["a.png", "b.png"]


def test_an_archive_writes_nowhere_else(pictures: Path, tmp_path: Path) -> None:
    archive = tmp_path / "pictures.tar"
    with tarfile.open(archive, "w") as made:
        made.add(pictures / "a.png", "a.png")
        made.add(pictures / "b.png", "../beside.png")
    extract_archive(archive, tmp_path / "out")
    assert [path.name for path in (tmp_path / "out").iterdir()] == ["a.png"]
    assert not (tmp_path / "beside.png").exists()


@pytest.fixture
def removed(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The folders that were to be removed: noted, and left where they are."""
    asked: list[Path] = []

    def note(path: str | Path, **_options: object) -> None:
        asked.append(Path(path))
        Path(path).rename(Path(path).with_name(f"{Path(path).name}.gone"))

    monkeypatch.setattr(shutil, "rmtree", note)
    return asked


def test_a_deleted_project_is_gone_and_its_name_free(pictures: Path, root: str, removed: list[Path]) -> None:
    name = _name()
    VFProjects.new_project(["car"], str(pictures), "Bounding Box", name, projects_folder=root)
    assert VFProjects.delete_project(name, root) is True and removed == [Path(root) / name]
    assert VFProjects.get_project(name, root) is None
    assert VFProjects.delete_project(name, root) is False and len(removed) == 1
    again = VFProjects.new_project(["bus"], str(pictures), "Bounding Box", name, projects_folder=root)
    assert again.folder == name and again.classes.names() == ["bus"]


def test_a_project_without_its_folder_can_be_deleted(pictures: Path, root: str, removed: list[Path]) -> None:
    name = _name()
    made = VFProjects.new_project(["car"], str(pictures), "Bounding Box", name, projects_folder=root)
    made.root.rename(made.root.with_name("elsewhere"))
    assert VFProjects.delete_project(name, root) is True and removed == []
    assert VFProjects.get_project(name, root) is None


@pytest.mark.parametrize("name", ["", "..", "/", "проект"])
def test_a_name_that_makes_no_folder_deletes_nothing(name: str, root: str, removed: list[Path]) -> None:
    ensure_organisation()
    Path(root).mkdir()
    assert VFProjects.delete_project(name, root) is False
    assert removed == []


def test_a_name_another_project_has_elsewhere_is_not_free(pictures: Path, root: str, tmp_path: Path) -> None:
    name = _name()
    VFProjects.new_project(["car"], str(pictures), "Bounding Box", name, projects_folder=root)
    other = VFProjects.new_project(
        ["car"], str(pictures), "Bounding Box", name, projects_folder=tmp_path / "others"
    )
    assert other.folder == f"{name}_1"


def test_a_name_without_latin_letters_gets_a_folder(root: str) -> None:
    ensure_organisation()
    assert projects.ensure_unique_project_name("проект", root).startswith("Project")


# ------------------------------------------------------------- what is in an archive
def _tar(archive: Path, members: list[tuple[str, bytes | str]], mode: str = "w") -> Path:
    """Files by name; one with a text is a link to it."""
    with tarfile.open(archive, mode) as made:
        for name, content in members:
            entry = tarfile.TarInfo(name)
            if isinstance(content, str):
                entry.type, entry.linkname = tarfile.SYMTYPE, content
                made.addfile(entry)
            else:
                entry.size = len(content)
                made.addfile(entry, io.BytesIO(content))
    return archive


def _unpacked(archive: Path, out: Path) -> dict[str, bytes]:
    extract_archive(archive, out)
    return {path.relative_to(out).as_posix(): path.read_bytes() for path in out.rglob("*") if path.is_file()}


@pytest.mark.parametrize("kind", ["zip", "tar"])
def test_names_from_the_root_of_a_disk_are_placed_below_the_folder(tmp_path: Path, kind: str) -> None:
    archive = tmp_path / f"a.{kind}"
    if kind == "zip":
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("/data/a.txt", b"a")
            bundle.writestr("//data/b.txt", b"b")
    else:
        _tar(archive, [("/data/a.txt", b"a"), ("//data/b.txt", b"b")])
    assert _unpacked(archive, tmp_path / "out") == {"data/a.txt": b"a", "data/b.txt": b"b"}


@pytest.mark.parametrize(
    ("ending", "mode"),
    [(".tar.bz2", "w:bz2"), (".tbz2", "w:bz2"), (".tar.xz", "w:xz"), (".txz", "w:xz"), (".TAR.GZ", "w:gz")],
)
def test_every_compressed_tar_is_unpacked(tmp_path: Path, ending: str, mode: str) -> None:
    archive = _tar(tmp_path / f"a{ending}", [("a.txt", b"a")], mode)
    assert _unpacked(archive, tmp_path / "out") == {"a.txt": b"a"}


def test_a_project_is_made_from_one(pictures: Path, root: str, tmp_path: Path) -> None:
    archive = tmp_path / "pictures.tar.xz"
    with tarfile.open(archive, "w:xz") as made:
        made.add(pictures, "pictures")
    repo = VFProjects.new_project(["car"], str(archive), "Bounding Box", _name(), projects_folder=root)
    assert len(repo.images.all()) == 2


def test_another_kind_of_archive_is_refused(tmp_path: Path) -> None:
    archive = tmp_path / "a.7z"
    archive.write_bytes(b"7z")
    with pytest.raises(ValidationFailed, match="zip, tar"):
        extract_archive(archive, tmp_path / "out")


def test_what_leads_out_is_left_and_said(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    (tmp_path / "secret.txt").write_text("secret")
    members: list[tuple[str, bytes | str]] = [
        ("sub/a.txt", b"a"),
        ("same.txt", "sub/a.txt"),
        ("sub/again.txt", "../same.txt"),
        ("../up.txt", b"up"),
        ("out.txt", "../secret.txt"),
        ("far.txt", str(tmp_path / "secret.txt")),
        ("sub/none.txt", "nothing.txt"),
        ("round.txt", "round.txt"),
    ]
    found = _unpacked(_tar(tmp_path / "a.tar", members), tmp_path / "out")
    assert found == {"sub/a.txt": b"a", "same.txt": b"a", "sub/again.txt": b"a"}
    assert not (tmp_path / "up.txt").exists()
    for name in ("../up.txt", "out.txt", "far.txt", "sub/none.txt", "round.txt"):
        assert f": {name}" in caplog.text


def test_a_link_in_a_tar_of_a_whole_folder_is_a_copy(tmp_path: Path) -> None:
    """``tar -cf a.tar .`` writes ``./`` before each name."""
    members: list[tuple[str, bytes | str]] = [
        ("./d/a.txt", b"a"),
        ("./d/same.txt", "a.txt"),
        ("./b.txt", "d/a.txt"),
    ]
    found = _unpacked(_tar(tmp_path / "a.tar", members), tmp_path / "out")
    assert found == {"d/a.txt": b"a", "d/same.txt": b"a", "b.txt": b"a"}


@pytest.mark.parametrize("names", [("a", "a/b.txt"), ("a/b.txt", "a"), (f"{'x' * 300}.txt",)])
def test_names_that_no_disk_can_hold_together_are_refused(tmp_path: Path, names: tuple[str, ...]) -> None:
    archive = _tar(tmp_path / "a.tar", [(name, b"a") for name in names])
    with pytest.raises(ValidationFailed, match="cannot be written"):
        extract_archive(archive, tmp_path / "out")


@pytest.mark.skipif(os.name != "nt", reason="a file can have this name")
def test_a_name_that_is_a_part_of_another_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed, match="cannot be written"):
        extract_archive(_tar(tmp_path / "a.tar", [("d/a:b.txt", b"a")]), tmp_path / "out")


def test_an_archive_of_which_nothing_is_left_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed, match="Nothing"):
        extract_archive(_tar(tmp_path / "a.tar", [("../up.txt", b"up")]), tmp_path / "out")


def test_an_archive_that_does_not_fit_the_disk_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _tar(tmp_path / "a.tar", [("a.txt", b"12345")])
    usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage._replace(free=4))
    with pytest.raises(ValidationFailed, match="disk space"):
        extract_archive(archive, tmp_path / "out")
    assert not list((tmp_path / "out").iterdir())
