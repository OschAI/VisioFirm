"""The tasks and classes of an export: a version's own, and never one too few for the objects.

A commit stores them. One made before that has today's, and those only its objects still name.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from xml.etree import ElementTree

import pytest
import yaml
from conftest import ensure_organisation
from PIL import Image
from sqlalchemy import insert, update

from visiofirm.annotypes import export_formats, get_type
from visiofirm.db import agent_journal as journal
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import agent_session, dataset_commit
from visiofirm.domain import Annotation, AnnotationKind, BBox, Mask, SetupType
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.exporter import VFExporter
from visiofirm.schemas.classes import TaskCreate
from visiofirm.services import annotation_tasks
from visiofirm.services.annotating import undoing
from visiofirm.services.versions import (
    branches,
    committing,
    comparing,
    merging,
    reading,
    refs,
    snapshots,
)

BOXES = SetupType.BOUNDING_BOX
MASKS = SetupType.SEMANTIC_SEGMENTATION


def _project(root: Path, preset: SetupType = BOXES, images: int = 2, *, backwards: bool = False):
    """Images with a car on the left and a bus on the right of each."""
    folder = root / f"Classes{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(folder, name=folder.name, setup_type=preset, org_id=ensure_organisation())
    if repo.tasks.all():
        repo.classes.add(["car", "bus", "unused"])
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    paths = [repo.images_dir / f"im{index:02}.png" for index in range(images)]
    for path in paths:
        Image.new("RGB", (64, 48)).save(path)
    repo.images.add([(str(p.resolve()), 64, 48) for p in (reversed(paths) if backwards else paths)])
    for record in repo.images.all() if repo.tasks.all() else []:
        _save(repo, record.image_id, ["car", "bus"])
    return repo


def _save(repo: ProjectRepository, image_id: int, labels: list[str]) -> None:
    kind = repo.tasks.current().type_key
    shapes = [_shape(kind, label, index) for index, label in enumerate(labels)]
    repo.annotations.replace(image_id, shapes, user_id=None, mark_reviewed=False)


def _shape(kind: str, label: str, index: int) -> Annotation:
    if kind == "mask":
        before = 48 * 10 * index
        counts = (before, 48 * 10, 48 * 64 - before - 48 * 10)
        return Annotation(label=label, kind=AnnotationKind.MASK, mask=Mask(48, 64, counts))
    return Annotation(label=label, kind=AnnotationKind.RECT, box=BBox(4 + 20 * index, 6, 15, 14))


def _export(
    repo: ProjectRepository, name: str | None, ref: str | None = None, **options: object
) -> dict[str, bytes]:
    source = snapshots.snapshot(repo, ref) if ref else repo
    made = VFExporter(project=source, path=str(repo.root), format=name, **options)._generate_export()
    with zipfile.ZipFile(io.BytesIO(made.getvalue())) as archive:
        return {member: archive.read(member) for member in archive.namelist()}


def _tag(repo: ProjectRepository, name: str = "v1") -> str:
    sha = committing.commit(repo, "As it was").sha
    refs.create_tag(repo, name)
    return sha


def as_an_older_version_stored_it(repo: ProjectRepository, sha: str) -> None:
    """What 1.6.1 and the beta stored of a commit: the images alone, and no task on those of the oldest."""
    oldest = min(task.task_id for task in repo.tasks.all(archived=True))
    images = {}
    for name, digest in reading.read(repo, sha).images.items():
        content = repo.blobs.load([digest])[digest]
        older = [{k: v for k, v in item.items() if (k, v) != ("task", oldest)} for item in content]
        (images[name],) = repo.blobs.store([older])
    mine = (dataset_commit.c.project_id == repo.project_id, dataset_commit.c.sha == sha)
    packed = zlib.compress(json.dumps(images, sort_keys=True).encode())
    with transaction() as conn:
        conn.execute(update(dataset_commit).where(*mine).values(manifest=packed, home_task_id=None))


def bring_to_date() -> None:
    """What migration 0026 does with what is stored."""
    migration = import_module("visiofirm.db.migrations.versions.0026_commit_home")
    with transaction() as conn:
        homes = migration._homes(conn)
        migration._name_branches(conn, homes)
        migration._name_journals(conn, homes)


def _upgraded(repo: ProjectRepository, sha: str) -> None:
    as_an_older_version_stored_it(repo, sha)
    bring_to_date()


def _two_tasks(root: Path) -> ProjectRepository:
    """On each image a car of the oldest task and a bus of the other, tagged; both are boxes."""
    repo = _project(root, SetupType.MULTI_TASK)
    for key in ("one", "two"):
        annotation_tasks.add_task(repo, TaskCreate(key=key, type="box", classes=["car", "bus"]))
    one, two = repo.tasks.all()
    for record in repo.images.all():
        _save(repo.for_task(one), record.image_id, ["car"])
        _save(repo.for_task(two), record.image_id, ["bus"])
    _tag(repo)
    return repo


def _without_the_oldest(repo: ProjectRepository) -> int:
    """Deletes the task ``one`` with its objects; the id it had."""
    gone = repo.tasks.named("one").task_id
    for record in repo.images.all():
        repo.for_task("one").annotations.replace(record.image_id, [], user_id=None, mark_reviewed=False)
    annotation_tasks.remove_task(repo, "one")
    return gone


def _filed(items: Iterable[Annotation]) -> dict[str, int | None]:
    return {a.label: a.task_id for a in items}


def _yolo(files: dict[str, bytes]) -> tuple[list[str], list[list[str]]]:
    """The names of ``data.yaml``, and the class of each line of each label file."""
    names = yaml.safe_load(files["data.yaml"])["names"]
    lines = [data.decode().splitlines() for member, data in sorted(files.items()) if member.endswith(".txt")]
    return names, [sorted(names[int(line.split()[0])] for line in held) for held in lines]


def _coco(files: dict[str, bytes]) -> tuple[list[str], list[str]]:
    held = json.loads(files["annotations/instances_train.json"])
    names = {category["id"]: category["name"] for category in held["categories"]}
    return list(names.values()), sorted(names[a["category_id"]] for a in held["annotations"])


@pytest.fixture
def older(tmp_path: Path) -> ProjectRepository:
    """Tagged by an older version, then changed in every way classes can be."""
    repo = _project(tmp_path)
    _upgraded(repo, _tag(repo))
    _change(repo)
    return repo


def _change(repo: ProjectRepository) -> None:
    repo.classes.rename("bus", "coach")
    repo.classes.delete("unused")
    repo.classes.add(["van"])
    repo.classes.reorder(["van", "coach", "car"])


# Today's classes as they are numbered today, "van" too, which nothing used, then the one only the version has.
OLDER = ["van", "coach", "car", "bus"]


def test_a_commit_of_an_older_version_keeps_every_object_in_yolo_and_coco(older) -> None:
    assert _yolo(_export(older, "YOLO", "v1")) == (OLDER, [["bus", "car"]] * 2)
    assert _coco(_export(older, "COCO", "v1")) == (OLDER, ["bus", "bus", "car", "car"])


def test_a_commit_of_an_older_version_lists_its_classes_everywhere(older) -> None:
    unified = _export(older, "VISIOFIRM_JSONL", "v1")
    assert [task["classes"] for task in json.loads(unified["tasks.json"])] == [OLDER]
    labels = ElementTree.fromstring(_export(older, "CVAT_XML", "v1")["annotations/annotations.xml"])
    assert [label.findtext("name") for label in labels.iter("label")] == OLDER


def test_a_commit_of_an_older_version_orders_its_classes_by_todays_list_then_by_name(tmp_path) -> None:
    repo = _project(tmp_path)
    repo.classes.add(["zebra", "ant"])
    _save(repo, repo.images.all()[0].image_id, ["ant", "zebra", "bus", "car"])
    _upgraded(repo, _tag(repo))
    repo.classes.reorder(["bus", "car", "unused", "zebra", "ant"])
    for name in ("zebra", "ant"):
        repo.classes.rename(name, f"{name}s")
    assert _yolo(_export(repo, "YOLO", "v1"))[0] == ["bus", "car", "unused", "zebras", "ants", "ant", "zebra"]


def test_a_commit_of_an_older_version_keeps_every_mask(tmp_path) -> None:
    repo = _project(tmp_path, MASKS)
    _upgraded(repo, _tag(repo))
    _change(repo)
    files = _export(repo, "MASK", "v1")
    assert [c["name"] for c in json.loads(files["classes.json"])] == ["unlabelled", *OLDER]
    with Image.open(io.BytesIO(files["train/labels/im00.png"])) as picture:
        assert set(picture.tobytes()) == {0, 3, 4}


def test_a_version_has_its_own_tasks(tmp_path) -> None:
    repo = _project(tmp_path, SetupType.MULTI_TASK)
    for key in ("one", "two", "three"):
        annotation_tasks.add_task(repo, TaskCreate(key=key, type="box", classes=["car", "bus"]))
    image = repo.images.all()[0].image_id
    held = [replace(_shape("box", "car", 0), task_id=task.task_id) for task in repo.tasks.all()]
    repo.annotations.replace(image, held, user_id=None, mark_reviewed=False)
    _tag(repo)
    before = {name: _export(repo, name, "v1") for name in ("COCO", "VISIOFIRM_JSONL")}

    repo.tasks.update("three", position=0, name="Third")
    repo.tasks.archive("two")
    repo.for_task("one").annotations.replace(image, [], user_id=None, mark_reviewed=False)
    annotation_tasks.remove_task(repo, "one")
    annotation_tasks.add_task(repo, TaskCreate(key="four", type="box", classes=["car"]))

    after = {name: _export(repo, name, "v1") for name in before}
    assert before["COCO"].keys() == after["COCO"].keys()
    assert before["VISIOFIRM_JSONL"] == after["VISIOFIRM_JSONL"]


def test_a_version_exports_each_task_with_its_own_images_and_objects(tmp_path) -> None:
    """The first image is only of one task, the second only of the other; each task has a format of its own."""
    repo = _project(tmp_path, SetupType.MULTI_TASK)
    for key, label in (("one", "car"), ("two", "bus")):
        annotation_tasks.add_task(repo, TaskCreate(key=key, type="box", classes=[label]))
    first, second = (record.image_id for record in repo.images.all())
    _save(repo.for_task("one"), first, ["car"])
    _save(repo.for_task("two"), second, ["bus"])
    _tag(repo)
    for task, image in (("one", first), ("two", second)):
        repo.for_task(task).annotations.replace(image, [], user_id=None, mark_reviewed=False)

    source = snapshots.snapshot(repo, "v1")
    for task, image, label in (("one", first, "car"), ("two", second, "bus")):
        part = source.for_task(task)
        assert [record.image_id for record in part.images.annotated()] == [image]
        assert {i: [a.label for a in on] for i, on in part.annotations.by_image().items()} == {image: [label]}

    files = _export(repo, None, "v1", tasks={"one": "COCO", "two": "YOLO"})
    coco = {name.removeprefix("one/"): data for name, data in files.items() if name.startswith("one/")}
    yolo = {name.removeprefix("two/"): data for name, data in files.items() if name.startswith("two/")}
    assert _coco(coco) == (["car"], ["car"]) and _yolo(yolo) == (["bus"], [["bus"]])
    pictures = [[Path(n).name for n in part if n.endswith(".png")] for part in (coco, yolo)]
    assert pictures == [["im00.png"], ["im01.png"]]


def test_a_version_of_a_video_project_is_not_exported(tmp_path) -> None:
    repo = _project(tmp_path, SetupType.VIDEO_DETECTION, images=0)
    _tag(repo)
    with pytest.raises(ValidationFailed, match="not supported for video projects"):
        _export(repo, "COCO_VIDEO", "v1")


@pytest.mark.parametrize("given", [None, 7, object()])
def test_what_is_no_project_is_not_exported(tmp_path, given) -> None:
    with pytest.raises(ValidationFailed, match="Expected a project or its folder"):
        VFExporter(project=given, path=str(tmp_path), format="COCO")


def test_a_commit_of_an_older_version_keeps_the_objects_of_a_task_deleted_since(tmp_path) -> None:
    repo = _two_tasks(tmp_path)
    _upgraded(repo, refs.head(repo))
    for record in repo.images.all():
        repo.for_task("two").annotations.replace(record.image_id, [], user_id=None, mark_reviewed=False)
    annotation_tasks.remove_task(repo, "two")
    lines = _export(repo, "VISIOFIRM_JSONL", "v1")["visiofirm.jsonl"].decode().splitlines()
    assert [len(json.loads(line)["objects"]) for line in lines] == [2, 2]


def test_a_live_export_adds_a_class_it_does_not_know(tmp_path) -> None:
    repo = _project(tmp_path)
    _save(repo, repo.images.all()[0].image_id, ["car", "stranger"])
    names = ["car", "bus", "unused", "stranger"]
    assert _yolo(_export(repo, "YOLO")) == (names, [["car", "stranger"], ["bus", "car"]])
    assert _coco(_export(repo, "COCO")) == (names, ["bus", "car", "car", "stranger"])
    (task,) = json.loads(_export(repo, "VISIOFIRM_JSONL")["tasks.json"])
    assert task["classes"] == names


def test_an_export_of_a_version_carries_todays_name(tmp_path) -> None:
    repo = _project(tmp_path)
    _tag(repo)
    repo.project.update(name="Renamed", description="Since the tag")
    info = json.loads(_export(repo, "COCO", "v1")["annotations/instances_train.json"])["info"]
    assert (info["project_name"], info["project_description"]) == ("Renamed", "Since the tag")


def test_merging_a_branch_brings_back_the_classes_of_its_objects(tmp_path) -> None:
    repo = _project(tmp_path)
    _tag(repo)
    branches.create_branch(repo, "work")
    image = repo.images.all()[0].image_id
    branches.write_branch(repo, "work", image, [_shape("box", "unused", 0)])
    committing.commit(repo, "On the branch", branch="work")
    repo.classes.delete("unused")
    merging.merge(repo, "work")
    assert [a.label for a in repo.annotations.of_image(image)] == ["unused"]
    assert repo.classes.names() == ["car", "bus", "unused"]


def test_undoing_a_session_brings_back_the_classes_of_its_objects(tmp_path) -> None:
    repo = _project(tmp_path)
    image = repo.images.all()[0].image_id
    with transaction() as conn:
        conn.execute(insert(agent_session).values(id=repo.folder, user_id=1, channel="mcp"))
    held = {"image_id": image, "project_id": repo.project_id, "rows": repo.annotations.rows(image)}
    journal.append_entries(repo.folder, "journal", [held])
    repo.classes.delete("bus", delete_annotations=True)
    undoing.undo_session(repo, repo.folder)
    assert sorted(a.label for a in repo.annotations.of_image(image)) == ["bus", "car"]
    assert repo.classes.names() == ["car", "unused", "bus"]


@pytest.mark.parametrize("back", ["merge", "undo"])
def test_labels_come_back_as_a_save_stored_them(tmp_path, back) -> None:
    """Spaces around one are kept, and its class is called the same; a blank one has no class."""
    repo = _project(tmp_path)
    image = repo.images.all()[0].image_id
    labels = ["", " tram", "car"]
    if back == "merge":
        branches.create_branch(repo, "work")
        shapes = [_shape("box", label, index) for index, label in enumerate(labels)]
        before = repo.annotations.of_image(image)
        _save(repo, image, labels)  # a branch takes a blank one only where the image has it, as from 1.6
        branches.write_branch(repo, "work", image, shapes)
        repo.annotations.replace(image, before, user_id=None)
        merging.merge(repo, "work")
    else:
        _save(repo, image, labels)
        with transaction() as conn:
            conn.execute(insert(agent_session).values(id=repo.folder, user_id=1, channel="mcp"))
        held = {"image_id": image, "project_id": repo.project_id, "rows": repo.annotations.rows(image)}
        journal.append_entries(repo.folder, "journal", [held])
        _save(repo, image, [])
        undoing.undo_session(repo, repo.folder)
    assert sorted(a.label for a in repo.annotations.of_image(image)) == labels
    assert repo.classes.names() == ["car", "bus", "unused", " tram"]


# ------------------------------------------------------------------ after the oldest task was deleted
def test_a_version_is_read_and_compared_with_the_tasks_it_had(tmp_path) -> None:
    repo = _two_tasks(tmp_path)
    first, second = (record.image_id for record in repo.images.all())
    branches.create_branch(repo, "work")
    branches.write_branch(
        repo, "work", second, [replace(_shape("box", "car", 1), task_id=repo.tasks.all()[0].task_id)]
    )
    gone = _without_the_oldest(repo)
    kept = repo.tasks.named("two").task_id
    assert _filed(reading.annotations_at(repo, first, "v1")) == {"car": gone, "bus": kept}
    assert _filed(reading.annotations_at(repo, first, "work")) == {"car": gone, "bus": kept}
    assert _filed(reading.annotations_at(repo, second, "work")) == {"car": gone}
    assert _filed(reading.annotations_at(repo.for_task("two"), first, "v1")) == {"bus": kept}
    assert _filed(snapshots.snapshot(repo, "v1").annotations.by_image()[first]) == {"car": gone, "bus": kept}
    changes = comparing.diff(repo, "v1", None)["summary"]
    assert changes == {"images_changed": 2, "added": 0, "removed": 2, "relabeled": 0, "moved": 0}
    committing.commit(repo, "Without the oldest task")
    assert reading.uncommitted(repo) == 0


def test_a_branch_from_before_is_written_and_merged_with_the_tasks_it_had(tmp_path) -> None:
    repo = _two_tasks(tmp_path)
    first, second = (record.image_id for record in repo.images.all())
    branches.create_branch(repo, "work")
    gone = _without_the_oldest(repo)
    kept = repo.tasks.named("two").task_id
    held = reading.annotations_at(repo, second, "work")
    branches.write_branch(repo, "work", second, held)
    assert reading.uncommitted(repo, "work") == 0
    branches.write_branch(
        repo.for_task("two"), "work", first, [replace(_shape("box", "car", 2), task_id=kept)]
    )
    found = reading.annotations_at(repo, first, "work")
    assert sorted(a.task_id for a in found) == [gone, kept]
    merging.merge(repo, "work", strategy="theirs")
    assert _filed(repo.annotations.of_image(first)) == {"car": kept}
    assert len(repo.annotations.of_image(first)) == 1


def test_a_version_whose_task_is_not_known_says_so(tmp_path) -> None:
    repo = _two_tasks(tmp_path)
    sha = refs.head(repo)
    first = repo.images.all()[0].image_id
    as_an_older_version_stored_it(repo, sha)
    _without_the_oldest(repo)  # by the beta, which kept nothing about it
    bring_to_date()
    for read in (
        lambda: reading.annotations_at(repo, first, "v1"),
        lambda: _export(repo, "COCO", "v1"),
    ):
        with pytest.raises(ValidationFailed, match="task is not known"):
            read()
    assert comparing.diff(repo, "v1", None)["summary"]["removed"] == 2
    committing.commit(repo, "The work goes on")
    assert _filed(reading.annotations_at(repo, first, None)) == {"bus": repo.tasks.all()[0].task_id}


def test_an_older_version_keeps_its_task_when_nothing_in_it_tells(tmp_path) -> None:
    repo = _project(tmp_path)
    _upgraded(repo, _tag(repo))
    oldest = repo.tasks.all()[0]
    annotation_tasks.add_task(repo, TaskCreate(key="later", type="box", classes=["car"]))
    first, second = (record.image_id for record in repo.images.all())
    for image in (first, second):
        repo.for_task(oldest).annotations.replace(image, [], user_id=None, mark_reviewed=False)
    annotation_tasks.remove_task(repo, oldest.key)
    assert {a.task_id for a in reading.annotations_at(repo, first, "v1")} == {oldest.task_id}


def test_an_undo_does_not_give_a_deleted_tasks_objects_to_another(tmp_path) -> None:
    repo = _two_tasks(tmp_path)
    with transaction() as conn:
        conn.execute(insert(agent_session).values(id=repo.folder, user_id=1, channel="mcp"))
    for record in repo.images.all():
        rows = repo.annotations.rows(record.image_id)
        held = {"image_id": record.image_id, "project_id": repo.project_id, "rows": rows}
        journal.append_entries(repo.folder, "journal", [held])
    first = repo.images.all()[0].image_id
    _without_the_oldest(repo)
    _save(repo.for_task("two"), first, [])
    with pytest.raises(Conflict, match="deleted since"):
        undoing.undo_session(repo, repo.folder)
    assert repo.annotations.of_image(first) == []


# ------------------------------------------------------------------ the same export twice
SPLITS = {"split_choices": ["train", "val"], "split_ratios": {"train": 70, "val": 30}}


@pytest.mark.parametrize("name", export_formats(get_type("box"), "image"))
def test_two_exports_are_the_same(tmp_path, name) -> None:
    repo = _project(tmp_path, images=12)
    first, second = _export(repo, name, **SPLITS), _export(repo, name, **SPLITS)
    assert list(first.items()) == list(second.items())


def test_the_splits_do_not_depend_on_the_order_images_were_added_in(tmp_path) -> None:
    drawn = []
    for backwards in (False, True):
        files = _export(_project(tmp_path, images=12, backwards=backwards), "YOLO", **SPLITS)
        drawn.append([member for member in files if "/images/" in member])
    assert drawn[0] == drawn[1]
    assert sorted(drawn[0]) != drawn[0]
