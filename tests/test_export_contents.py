"""An export says how many images it holds: the annotated, those found empty, and the others when asked for."""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from pathlib import Path

import pytest
from conftest import ensure_organisation
from formats.pictures import PICTURES
from formats.projects import empty_project
from formats.shapes import OBJECTS
from media_site import media_site
from PIL import Image

from visiofirm.accounts.access import project_root
from visiofirm.annotypes import all_types, export_formats
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.exporter import VFExporter
from visiofirm.schemas.classes import TaskCreate
from visiofirm.schemas.exports import ExportScope
from visiofirm.services.annotation_tasks import add_task
from visiofirm.services.exports.archive import contents_in
from visiofirm.services.exports.selection import contents_of
from visiofirm.services.imports.project import import_annotations
from visiofirm.services.versions import committing, refs, snapshots

BOX = Annotation("car", AnnotationKind.RECT, box=BBox(2, 2, 10, 10))


def _project(
    folder: Path, name: str = "Held", setup: SetupType = SetupType.BOUNDING_BOX
) -> ProjectRepository:
    folder_name = f"{name}-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        folder / folder_name, name=name, setup_type=setup, org_id=ensure_organisation()
    )
    if setup is SetupType.BOUNDING_BOX:
        repo.classes.add(["car"])
    return _filled(repo)


def _filled(repo: ProjectRepository) -> ProjectRepository:
    """``drawn.png`` has a box, ``clear.png`` was approved with none, ``closed.png`` is done with none; two are new."""
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    paths = [repo.images_dir / f"{stem}.png" for stem in ("drawn", "clear", "closed", "new1", "new2")]
    for path in paths:
        Image.new("RGB", (32, 24)).save(path)
    repo.images.add([(str(path.resolve()), 32, 24) for path in paths])
    ids = repo.images.ids_named([path.name for path in paths])
    if repo.setup_type is SetupType.BOUNDING_BOX:
        repo.annotations.replace(ids["drawn.png"], [BOX], user_id=None, mark_reviewed=False)
    repo.images.set_reviewed([ids["clear.png"]], None)
    repo.images.set_stage([ids["closed.png"]], "done")
    return repo


def _exported(source, folder: Path, fmt: str | None, **options) -> zipfile.ZipFile:
    return zipfile.ZipFile(VFExporter(project=source, path=str(folder), format=fmt, **options).export())


def _pictures(archive: zipfile.ZipFile, below: str = "") -> set[str]:
    return {Path(n).name for n in archive.namelist() if n.startswith(below) and n.endswith(".png")}


def test_images_found_empty_are_in_it_and_the_others_only_when_asked_for(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    archive = _exported(repo, tmp_path / "a", "COCO")
    assert _pictures(archive) == {"drawn.png", "clear.png", "closed.png"}
    said = contents_in(Path(archive.filename or ""))
    assert said and said.model_dump() == {
        "images": 3, "annotated": 1, "empty": 2, "unannotated": 0, "left_out": 2,
    }  # fmt: skip
    every = _exported(repo, tmp_path / "b", "COCO", unannotated=True)
    images = json.loads(every.read("annotations/instances_train.json"))["images"]
    assert {i["file_name"]: i.get("annotated", True) for i in images} == {
        "drawn.png": True, "clear.png": True, "closed.png": True, "new1.png": False, "new2.png": False,
    }  # fmt: skip


def test_a_yolo_label_file_that_is_empty_says_that_somebody_looked(tmp_path: Path) -> None:
    archive = _exported(_project(tmp_path), tmp_path / "a", "YOLO", unannotated=True)
    labels = {Path(n).stem: archive.read(n) for n in archive.namelist() if "/labels/" in n}
    assert labels.keys() == {"drawn", "clear", "closed"} and labels["clear"] == b""
    assert len(_pictures(archive)) == 5


def test_a_selection_counts_only_what_was_selected(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    archive = _exported(repo, tmp_path / "a", "COCO", selected_images=["clear.png", "new1.png"])
    said = contents_in(Path(archive.filename or ""))
    assert said and (said.images, said.empty, said.left_out) == (1, 1, 1)
    with pytest.raises(ValidationFailed, match="No annotated images"):
        _exported(repo, tmp_path / "b", "COCO", selected_images=["new1.png"])


def test_an_image_that_is_gone_is_not_counted(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    (repo.images_dir / "clear.png").unlink()
    said = contents_in(Path(_exported(repo, tmp_path / "a", "COCO").filename or ""))
    assert said and (said.images, said.empty) == (2, 1)


def test_a_version_is_exported_as_before(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    committing.commit(repo, "one")
    refs.create_tag(repo, "v1")
    version = snapshots.snapshot(repo, "v1")
    assert _pictures(_exported(version, tmp_path / "a", "COCO")) == {"drawn.png"}
    with pytest.raises(ValidationFailed, match="A version does not say"):
        _exported(version, tmp_path / "b", "COCO", unannotated=True)


def test_an_image_of_another_task_is_no_empty_one_of_this(tmp_path: Path) -> None:
    repo = _project(tmp_path, setup=SetupType.MULTI_TASK)
    for key in ("cars", "vans"):
        add_task(repo, TaskCreate(key=key, type="box", classes=["car"]))
    drawn = repo.images.ids_named(["drawn.png"])["drawn.png"]
    repo.for_task("cars").annotations.replace(drawn, [BOX], user_id=None, mark_reviewed=False)
    archive = _exported(repo, tmp_path / "a", "COCO")
    assert _pictures(archive, "cars/") == {"drawn.png", "clear.png", "closed.png"}
    assert _pictures(archive, "vans/") == {"clear.png", "closed.png"}
    every = _exported(repo, tmp_path / "b", "COCO", unannotated=True)
    images = json.loads(every.read("vans/annotations/instances_train.json"))["images"]
    assert {i["file_name"] for i in images if i.get("annotated") is False} == {
        "drawn.png",
        "new1.png",
        "new2.png",
    }


_WRITTEN = [
    (k.key, f)
    for k in all_types()
    if "image" in k.media and k.key in OBJECTS
    for f in export_formats(k, "image")
]


@pytest.mark.parametrize(("kind", "fmt"), _WRITTEN)
def test_every_format_takes_an_image_with_nothing_on_it(kind: str, fmt: str, tmp_path: Path) -> None:
    repo = empty_project(kind, "image")
    repo.images.set_reviewed([record.image_id for record in repo.images.all()], None)
    said = contents_in(Path(_exported(repo, tmp_path, fmt).filename or ""))
    assert said and said.images == said.empty == len(PICTURES)


def test_the_api_says_it_before_and_after() -> None:
    expected = {"images": 3, "annotated": 1, "empty": 2, "unannotated": 0, "left_out": 2}
    with media_site("heldbytheapi") as site:
        project = str(uuid.uuid4().hex)
        site.api.post("/projects", json={"name": project, "setup_type": "Bounding Box", "classes": ["car"]})
        repo = _filled(ProjectRepository.open(project_root(project)))
        at = f"/projects/{repo.folder}/exports"
        assert site.api.post(f"{at}/contents", json={}).json() == expected
        chosen = site.api.post(f"{at}/contents", json={"images": ["new1.png"], "unannotated": True}).json()
        assert (chosen["images"], chosen["unannotated"], chosen["left_out"]) == (1, 1, 0)
        answer = site.api.post(at, json={"format": "COCO"})
        assert json.loads(answer.headers["X-Export-Contents"]) == expected
        assert len(_pictures(zipfile.ZipFile(io.BytesIO(answer.content)))) == 3


def test_coco_names_no_licence_that_nobody_gave(tmp_path: Path) -> None:
    archive = _exported(_project(tmp_path), tmp_path / "a", "COCO")
    assert json.loads(archive.read("annotations/instances_train.json"))["licenses"] == []


def _two_tasks(folder: Path) -> ProjectRepository:
    """``drawn.png`` has a box of task ``cars`` only, ``new1.png`` one of ``vans`` only."""
    repo = _project(folder, setup=SetupType.MULTI_TASK)
    for key, name in (("cars", "drawn.png"), ("vans", "new1.png")):
        add_task(repo, TaskCreate(key=key, type="box", classes=["bus", "car"]))
        image_id = repo.images.ids_named([name])[name]
        repo.for_task(key).annotations.replace(image_id, [BOX], user_id=None, mark_reviewed=False)
    return repo


@pytest.mark.parametrize("fmt", ["COCO", "YOLO"])
def test_an_export_of_one_task_does_not_call_the_images_of_another_empty(tmp_path: Path, fmt: str) -> None:
    repo = _two_tasks(tmp_path)
    archive = _exported(repo, tmp_path / "a", None, tasks={"vans": fmt})
    assert _pictures(archive) == {"new1.png", "clear.png", "closed.png"}
    said = contents_in(Path(archive.filename or ""))
    assert said == contents_of(repo, ExportScope(tasks={"vans": fmt}))
    assert (said.images, said.annotated, said.empty, said.left_out) == (3, 1, 2, 2)

    every = _exported(repo, tmp_path / "b", None, tasks={"vans": fmt}, unannotated=True)
    said = contents_in(Path(every.filename or ""))
    assert said == contents_of(repo, ExportScope(tasks={"vans": fmt}, unannotated=True))
    assert (said.images, said.annotated, said.empty, said.unannotated) == (5, 1, 2, 2)

    for number, held in enumerate((archive, every)):
        again = _empty_copy(tmp_path / f"copy{number}")
        held.extractall(tmp_path / f"in{number}")
        import_annotations(again, tmp_path / f"in{number}")
        done = {Path(record.path).name for record in again.images.finished_empty()}
        assert done == {"clear.png", "closed.png"}


def _empty_copy(folder: Path) -> ProjectRepository:
    """The same pictures in a new project, none of them looked at."""
    repo = ProjectRepository.create(
        folder / uuid.uuid4().hex,
        name="Copy",
        setup_type=SetupType.BOUNDING_BOX,
        org_id=ensure_organisation(),
    )
    repo.classes.add(["bus", "car"])
    names = ("drawn", "clear", "closed", "new1", "new2")
    repo.images.add([(str(repo.images_dir / f"{name}.png"), 32, 24) for name in names])
    return repo


def test_a_version_of_one_task_keeps_its_class_numbers_and_leaves_the_others_images_out(
    tmp_path: Path,
) -> None:
    repo = _two_tasks(tmp_path)
    committing.commit(repo, "one")
    refs.create_tag(repo, "v1")
    archive = _exported(snapshots.snapshot(repo, "v1"), tmp_path / "a", None, tasks={"vans": "YOLO"})
    assert _pictures(archive) == {"new1.png"}
    assert archive.read("train/labels/new1.txt").startswith(b"1 ")  # "car" is the second class
