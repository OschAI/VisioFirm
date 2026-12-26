"""Bulk work stopped part way keeps whole batches, and finished exports do not pile up on disk."""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest
from conftest import ensure_organisation
from PIL import Image
from sqlalchemy import event

from visiofirm import events
from visiofirm.core.actor import Actor
from visiofirm.db.engine import get_engine
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.plugins import registry
from visiofirm.schemas import BulkRequest
from visiofirm.schemas.labels import SchemaUpdate
from visiofirm.services import bulk, kept_exports
from visiofirm.services.jobs import Job, JobCancelled, JobHandle
from visiofirm.services.media import deletion
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses import answers

USER = 1


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    return _project(tmp_path)


def _project(root: Path) -> ProjectRepository:
    name = f"bulk-{uuid.uuid4().hex[:8]}"
    found = ProjectRepository.create(
        root / name, name=name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    found.classes.add(["car"])
    found.images_dir.mkdir(parents=True, exist_ok=True)
    paths = [found.images_dir / f"i{index}.png" for index in range(5)]
    for path in paths:
        Image.new("RGB", (8, 8)).save(path)
    found.images.add([(str(path), 8, 8) for path in paths])
    return found


@pytest.fixture
def heard() -> Iterator[list[events.Event]]:
    found: list[events.Event] = []
    events.subscribe("images.*", found.append)
    yield found
    events.unsubscribe(found.append)


def _run(repo: ProjectRepository, handle: JobHandle, **body: object) -> dict[str, object]:
    names = [path.name for path in sorted(repo.images_dir.glob("*.png"))]
    request = BulkRequest.model_validate({"images": names, **body})
    actor = Actor(user_id=USER, kind="human", channel="web")
    return bulk.run_bulk(repo, request, user_id=USER, actor=actor, handle=handle)


def _files(repo: ProjectRepository) -> list[str]:
    return sorted(path.name for path in repo.images_dir.glob("*.png"))


def test_a_cancelled_delete_keeps_whole_batches_and_says_what_it_did(
    repo: ProjectRepository, heard: list[events.Event], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bulk, "CHUNK", 2)
    job = Job(id="j", kind="bulk", key="k")
    handle = JobHandle(job, is_cancelled=lambda: (job.done or 0) >= 2)
    with pytest.raises(JobCancelled):
        _run(repo, handle, action="delete")
    assert job.done == 2 and job.total == 5
    assert _files(repo) == ["i2.png", "i3.png", "i4.png"] and repo.browser.counts().total == 3
    assert [(event.action, event.details["count"]) for event in heard] == [("images.deleted", 2)]
    assert heard[0].details["images"] == ["i0.png", "i1.png"]


def test_a_batch_that_fails_part_way_is_undone_whole(
    repo: ProjectRepository, heard: list[events.Event], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second batch deletes its rows and then fails: both its images and their files stay."""
    monkeypatch.setattr(bulk, "CHUNK", 2)
    delete = deletion.delete_images
    calls: list[int] = []

    def failing(where: ProjectRepository, ids: list[int]) -> list[str]:
        names = delete(where, ids)
        calls.append(len(ids))
        if len(calls) == 2:
            raise RuntimeError("the database went away")
        return names

    monkeypatch.setattr(deletion, "delete_images", failing)
    with pytest.raises(RuntimeError):
        _run(repo, JobHandle(Job(id="j", kind="bulk", key="k")), action="delete")
    assert _files(repo) == ["i2.png", "i3.png", "i4.png"] and repo.browser.counts().total == 3
    assert [event.details["count"] for event in heard] == [2]


def test_a_batch_whose_commit_fails_is_not_announced(
    repo: ProjectRepository, heard: list[events.Event], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bulk, "CHUNK", 2)
    commits: list[object] = []

    def failing(conn: object) -> None:
        commits.append(conn)
        if len(commits) == 2:
            raise RuntimeError("the disk is full")

    event.listen(get_engine(), "commit", failing)
    try:
        with pytest.raises(RuntimeError):
            _run(repo, JobHandle(Job(id="j", kind="bulk", key="k")), action="delete")
    finally:
        event.remove(get_engine(), "commit", failing)
    assert _files(repo) == ["i2.png", "i3.png", "i4.png"] and repo.browser.counts().total == 3
    assert [found.details["count"] for found in heard] == [2]
    assert heard[0].details["images"] == ["i0.png", "i1.png"]


def test_deleting_an_image_takes_every_file_kept_for_it(repo: ProjectRepository) -> None:
    from visiofirm.services.depth.maps import depth_path
    from visiofirm.storage import thumbnail_path

    first, second = repo.images.ids_named(["i0.png", "i1.png"]).values()
    kept = [thumbnail_path(repo, first), depth_path(repo, first)]
    for path in (*kept, thumbnail_path(repo, second)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    assert deletion.delete_images(repo, [first]) == ["i0.png"]
    assert not any(path.exists() for path in kept)
    assert thumbnail_path(repo, second).exists()


def test_another_projects_images_are_not_deleted(repo: ProjectRepository, tmp_path: Path) -> None:
    other = _project(tmp_path)
    theirs = other.images.ids_named(["i0.png"]).values()
    assert deletion.delete_images(repo, list(theirs)) == []
    assert other.browser.counts().total == 5 and len(_files(other)) == 5


def test_a_file_that_cannot_be_removed_holds_up_nothing_else(
    repo: ProjectRepository, heard: list[events.Event], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plugin's storage may fail with any error: the images are deleted, announced, and the rest cleaned up."""

    class Storage:
        def delete_many(self, paths: Sequence[str]) -> dict[str, str]:
            if any(path.endswith("i0.png") for path in paths):
                raise RuntimeError("no such bucket")
            return {}

    monkeypatch.setattr(registry, "storage", Storage())
    assert _run(repo, JobHandle(Job(id="j", kind="bulk", key="k")), action="delete") == {"deleted": 5}
    assert _files(repo) == [] and repo.browser.counts().total == 0
    assert [event.details["count"] for event in heard] == [5]


def _age(folder: Path, seconds: float) -> None:
    then = time.time() - seconds
    os.utime(folder, (then, then))


def _keep(repo: ProjectRepository) -> kept_exports.Kept:
    def build(folder: Path) -> Path:
        archive = folder / "data.zip"
        archive.write_bytes(b"zip")
        return archive

    return kept_exports.keep(repo, build)


@pytest.fixture
def exported(repo: ProjectRepository) -> Callable[[], dict[str, object]]:
    return lambda: _run(repo, JobHandle(Job(id="j", kind="bulk", key="k")), action="export", format="COCO")


def test_a_kept_export_is_served_for_a_day(repo: ProjectRepository) -> None:
    kept = _keep(repo)
    assert kept_exports.find(repo, kept.token, "data.zip").read_bytes() == b"zip"
    for wrong in (("../" + kept.token, "data.zip"), ("0" * 32, "data.zip"), (kept.token, "other.zip")):
        with pytest.raises(NotFound):
            kept_exports.find(repo, *wrong)
    other = _keep(repo)
    _age(other.archive.parent, kept_exports.KEEP_SECONDS + 1)
    with pytest.raises(NotFound):  # expired, even before anything swept it
        kept_exports.find(repo, other.token, "data.zip")
    kept_exports.sweep()
    assert not other.archive.exists() and kept.archive.exists()


def test_a_project_keeps_its_newest_exports_only(
    repo: ProjectRepository, exported: Callable[[], dict[str, object]]
) -> None:
    box = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 4, 4))
    repo.annotations.replace(repo.images.all()[0].image_id, [box], user_id=USER)
    kept = [_keep(repo) for _ in range(kept_exports.KEEP_PER_PROJECT)]
    for minutes, one in enumerate(reversed(kept), 1):
        _age(one.archive.parent, 60 * minutes)
    result = exported()
    assert kept_exports.find(repo, str(result["token"]), str(result["filename"])).is_file()
    assert [one.archive.exists() for one in kept] == [False] + [True] * (len(kept) - 1)


def test_an_export_being_built_is_neither_removed_nor_counted(repo: ProjectRepository) -> None:
    """One that takes long, while more than a project keeps are asked for and finish before it."""
    during: list[kept_exports.Kept] = []

    def slow(folder: Path) -> Path:
        archive = folder / "slow.zip"
        archive.write_bytes(b"half")
        during.extend(_keep(repo) for _ in range(kept_exports.KEEP_PER_PROJECT + 1))
        _age(folder, kept_exports.KEEP_SECONDS + 1)  # begun yesterday, and still written to
        kept_exports.sweep()
        archive.write_bytes(b"whole")
        return archive

    kept = kept_exports.keep(repo, slow)
    assert kept_exports.find(repo, kept.token, "slow.zip").read_bytes() == b"whole"
    assert sum(one.archive.exists() for one in during) == kept_exports.KEEP_PER_PROJECT - 1


def test_a_refused_export_leaves_nothing_behind(
    repo: ProjectRepository, exported: Callable[[], dict[str, object]]
) -> None:
    kept = [_keep(repo) for _ in range(kept_exports.KEEP_PER_PROJECT)]
    for _ in range(2):
        with pytest.raises(ValidationFailed):  # nothing is annotated
            exported()
    assert all(one.archive.exists() for one in kept)
    assert len(list(kept[0].archive.parent.parent.iterdir())) == len(kept)


def test_an_export_being_downloaded_is_not_removed(repo: ProjectRepository) -> None:
    kept = [_keep(repo) for _ in range(kept_exports.KEEP_PER_PROJECT)]
    for minutes, one in enumerate(reversed(kept), 1):
        _age(one.archive.parent, 60 * minutes)
    oldest = kept_exports.find(repo, kept[0].token, "data.zip")
    _keep(repo)
    assert oldest.exists()
    _age(oldest.parent, kept_exports.KEEP_SECONDS + 1)
    kept_exports.sweep()
    assert oldest.exists()


def test_a_folder_another_export_removes_meanwhile_is_no_error(repo: ProjectRepository) -> None:
    gone = _keep(repo).archive.parent.with_name("0" * 32)
    gone.symlink_to(gone.with_name("nowhere"))  # listed, but not there when looked at
    try:
        assert _keep(repo).archive.is_file()
    finally:
        gone.unlink(missing_ok=True)


def _tagged(repo: ProjectRepository, options: list[str]) -> None:
    document = read_schema(repo).model_dump(mode="json")
    tags = {"key": "tags", "type": "multi", "options": options}
    update = {"document": document | {"fields": [tags]}, "confirm": True}
    apply_schema(repo, SchemaUpdate.model_validate(update))


def _between_batches(monkeypatch: pytest.MonkeyPatch, change: Callable[[], object]) -> JobHandle:
    """A job in batches of two, during which ``change`` happens after the first."""
    monkeypatch.setattr(bulk, "CHUNK", 2)
    job = Job(id="j", kind="bulk", key="k")

    def look() -> bool:
        if job.done == 2:
            change()
        return False

    return JobHandle(job, is_cancelled=look)


@pytest.mark.parametrize(
    ("body", "said"),
    [
        ({"action": "flag"}, {"flagged": 4}),
        ({"action": "status", "stage": "in_review"}, {"updated": 4, "stage": "in_review"}),
        ({"action": "split", "split": "val"}, {"updated": 4, "split": "val"}),
        ({"action": "tag", "value": "wet"}, {"updated": 4, "field": "tags"}),
    ],
    ids=lambda value: value.get("action"),
)
def test_an_image_deleted_meanwhile_is_left_out(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch, body: dict[str, object], said: dict[str, object]
) -> None:
    _tagged(repo, ["wet", "dark"])
    gone = repo.images.ids_named(["i3.png"])["i3.png"]
    handle = _between_batches(monkeypatch, lambda: deletion.delete_images(repo, [gone]))
    assert _run(repo, handle, **body) == said


def test_a_tag_taken_from_the_schema_meanwhile_is_not_stored(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tagged(repo, ["wet", "dark"])
    ids = [record.image_id for record in repo.images.all()]
    handle = _between_batches(monkeypatch, lambda: _tagged(repo, ["dark"]))
    with pytest.raises(ValidationFailed):
        _run(repo, handle, action="tag", value="wet")
    assert [answers.get_response(repo, n).values for n in ids[2:]] == [{}] * 3
