"""What holds for every version: read whole, with tasks and classes of its own, and no one else's data."""

from __future__ import annotations

import io
import json
import threading
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from importlib import import_module
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from test_version_classes import (
    _coco,
    _export,
    _filed,
    _project,
    _save,
    _shape,
    _tag,
    _two_tasks,
    _without_the_oldest,
    as_an_older_version_stored_it,
    bring_to_date,
)

from visiofirm.core.actor import Actor, acting_as
from visiofirm.db import agent_journal as journal
from visiofirm.db.engine import connection, get_engine, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import agent_message, agent_session, dataset_commit
from visiofirm.domain import SetupType, VideoRecord
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.exporter import VFExporter
from visiofirm.schemas.classes import TaskCreate
from visiofirm.schemas.labels import SchemaUpdate
from visiofirm.services import annotation_tasks
from visiofirm.services.annotating import saving, undoing
from visiofirm.services.etags import etag
from visiofirm.services.media.deletion import delete_images
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.versions import (
    branches,
    committing,
    comparing,
    lineage,
    merging,
    reading,
    refs,
    snapshots,
)


def _classes(repo: ProjectRepository, ref: str) -> dict[str, list[str]]:
    """The tasks of a version and their classes, as its export tells."""
    made = VFExporter(
        project=snapshots.snapshot(repo, ref), path=str(repo.root), format="VISIOFIRM_JSONL"
    )._generate_export()
    with zipfile.ZipFile(io.BytesIO(made.getvalue())) as archive:
        return {task["key"]: task["classes"] for task in json.loads(archive.read("tasks.json"))}


@contextmanager
def _meanwhile(statement: str, action: Callable[[], object]) -> Iterator[None]:
    """Someone else's ``action``, just before the first query of the block that contains ``statement``."""
    done: list[threading.Thread] = []
    main = threading.get_ident()

    def run(conn: object, cursor: object, sql: str, *rest: object) -> None:
        if not done and threading.get_ident() == main and statement in sql:
            done.append(threading.Thread(target=action))
            done[0].start()
            done[0].join(timeout=1.5)  # it may have to wait for the block

    sa.event.listen(get_engine(), "before_cursor_execute", run)
    try:
        yield
    finally:
        sa.event.remove(get_engine(), "before_cursor_execute", run)
    assert done, "the block never asked it"
    done[0].join(timeout=30)
    assert not done[0].is_alive()


# --------------------------------------------------------------------- a branch has its own classes
def test_a_commit_on_a_branch_keeps_the_branchs_classes(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    _tag(repo)
    branches.create_branch(repo, "work")
    first = repo.images.all()[0].image_id
    repo.classes.rename("car", "auto")
    branches.write_branch(repo, "work", first, [_shape("box", "bus", 0), _shape("box", "truck", 1)])
    committing.commit(repo, "On the branch", branch="work")
    names, objects = _coco(_export(repo, "COCO", "work"))
    assert (names, objects) == (["car", "bus", "unused", "truck"], ["bus", "bus", "car", "truck"])


def test_a_commit_on_a_branch_keeps_a_task_that_main_deleted(tmp_path: Path) -> None:
    repo = _project(tmp_path, SetupType.MULTI_TASK)
    annotation_tasks.add_task(repo, TaskCreate(key="cars", type="box", classes=["car"]))
    annotation_tasks.add_task(repo, TaskCreate(key="signs", type="obb", classes=["zeta", "alpha"]))
    first, second = (record.image_id for record in repo.images.all())
    _save(repo.for_task("signs"), second, ["alpha"])
    _tag(repo)
    branches.create_branch(repo, "work")
    _save(repo.for_task("signs"), second, [])
    annotation_tasks.remove_task(repo, "signs")
    branches.write_branch(repo.for_task("cars"), "work", first, [_shape("box", "car", 0)])
    committing.commit(repo, "On the branch", branch="work")
    assert _classes(repo, "work") == {"cars": ["car"], "signs": ["zeta", "alpha"]}
    held = {task.key: task.type_key for task in snapshots.snapshot(repo, "work").tasks.all()}
    assert held == {"cars": "box", "signs": "obb"}


def test_a_commit_has_the_archived_tasks_its_objects_name(tmp_path: Path) -> None:
    repo = _two_tasks(tmp_path)
    branches.create_branch(repo, "work")
    repo.tasks.archive("one")
    first = repo.images.all()[0].image_id
    branches.write_branch(repo.for_task("two"), "work", first, [])
    committing.commit(repo, "On the branch", branch="work")
    with connection() as conn:
        packed = conn.execute(
            sa.select(dataset_commit.c.manifest).where(
                dataset_commit.c.sha == refs.head(repo, "work"),
                dataset_commit.c.project_id == repo.project_id,
            )
        ).scalar_one()
    assert packed
    assert _classes(repo, "work") == {"one": ["car", "bus"], "two": ["car", "bus"]}


def test_a_merge_keeps_mains_order_and_adds_the_branchs_new_classes(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    _tag(repo)
    branches.create_branch(repo, "work")
    first = repo.images.all()[0].image_id
    branches.write_branch(repo, "work", first, [_shape("box", "zebra", 0)])
    committing.commit(repo, "One", branch="work")
    branches.write_branch(repo, "work", first, [_shape("box", "zebra", 0), _shape("box", "ant", 1)])
    repo.classes.reorder(["unused", "bus", "car"])
    merging.merge(repo, "work")
    assert repo.classes.names() == ["unused", "bus", "car", "zebra", "ant"]
    refs.create_tag(repo, "merged")
    assert _coco(_export(repo, "COCO", "merged"))[0] == ["unused", "bus", "car", "zebra", "ant"]


def test_a_merge_tells_how_many_objects_have_no_task_left(tmp_path: Path) -> None:
    repo = _two_tasks(tmp_path)
    branches.create_branch(repo, "work")
    first = repo.images.all()[0].image_id
    _without_the_oldest(repo)
    branches.write_branch(repo.for_task("two"), "work", first, [_shape("box", "car", 2)])
    merged = merging.merge(repo, "work", strategy="theirs")
    assert merged["objects_left_out"] == 1 and merged["images_applied"] == 1
    assert _filed(repo.annotations.of_image(first)) == {"car": repo.tasks.all()[0].task_id}


# --------------------------------------------------------------------- every object names its task
def test_a_branch_from_nothing_names_its_tasks(tmp_path: Path) -> None:
    repo = _two_tasks(tmp_path)
    one = repo.tasks.named("one").task_id
    first = repo.images.all()[0].image_id
    branches.create_branch(repo, "empty", refs.EMPTY_REF)
    branches.write_branch(repo.for_task("one"), "empty", first, [_shape("box", "car", 0)])
    _without_the_oldest(repo)
    assert _filed(reading.annotations_at(repo, first, "empty")) == {"car": one}


def test_images_may_have_the_names_of_what_a_commit_holds(tmp_path: Path) -> None:
    repo = _project(tmp_path, images=0)
    names = ["home", "images", "tasks"]
    repo.images.add([(str(repo.images_dir / name), 64, 48) for name in names])
    for record in repo.images.all():
        _save(repo, record.image_id, ["car"])
    sha = _tag(repo)
    before = reading.read(repo, "v1").images
    as_an_older_version_stored_it(repo, sha)
    bring_to_date()
    assert reading.read(repo, "v1").images == before and sorted(before) == names
    assert reading.uncommitted(repo) == 0


# --------------------------------------------------------------------- read whole, at one moment
@pytest.mark.parametrize("read", ["annotations_at", "snapshot", "diff"])
def test_a_branch_is_read_whole_while_it_is_committed(tmp_path: Path, read: str) -> None:
    repo = _project(tmp_path)
    _tag(repo)
    branches.create_branch(repo, "work")
    first = repo.images.all()[0].image_id
    branches.write_branch(repo, "work", first, [_shape("box", "unused", 0)])
    with _meanwhile("FROM branch_entry", lambda: committing.commit(repo, "Now", branch="work")):
        if read == "annotations_at":
            assert _filed(reading.annotations_at(repo, first, "work")).keys() == {"unused"}
        elif read == "snapshot":
            assert _filed(snapshots.snapshot(repo, "work").annotations.by_image()[first]).keys() == {"unused"}
        else:
            assert comparing.diff(repo, "v1", "work")["summary"]["images_changed"] == 1


def test_a_task_saved_on_a_branch_keeps_what_others_saved_meanwhile(tmp_path: Path) -> None:
    repo = _two_tasks(tmp_path)
    branches.create_branch(repo, "work")
    first = repo.images.all()[0].image_id
    one, two = (repo.for_task(key) for key in ("one", "two"))

    def other() -> None:
        branches.write_branch(two, "work", first, [_shape("box", "car", 2), _shape("box", "bus", 1)])

    with _meanwhile("FROM annotation_blob", other):
        branches.write_branch(one, "work", first, [])
    found = reading.annotations_at(repo, first, "work")
    assert sorted(a.label for a in found) == ["bus", "car"]
    assert {a.task_id for a in found} == {repo.tasks.named("two").task_id}


def test_what_is_saved_while_a_branch_is_committed_stays(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    _tag(repo)
    branches.create_branch(repo, "work")
    first, second = (record.image_id for record in repo.images.all())
    branches.write_branch(repo, "work", first, [_shape("box", "unused", 0)])

    def save() -> None:
        branches.write_branch(repo, "work", second, [_shape("box", "unused", 0)])

    with _meanwhile("FROM project_class", save):
        committing.commit(repo, "On the branch", branch="work")
    assert _filed(reading.annotations_at(repo, second, "work")).keys() == {"unused"}


def test_a_commit_has_the_classes_its_objects_had_then(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    with _meanwhile("FROM project_class", lambda: repo.classes.rename("car", "auto")):
        _tag(repo)
    assert _coco(_export(repo, "COCO", "v1")) == (["car", "bus", "unused"], ["bus", "bus", "car", "car"])


def _later(action: Callable[[], object], refused: list[Exception]) -> Callable[[], None]:
    """The action of someone who may be told that another was first."""

    def run() -> None:
        try:
            action()
        except Conflict as error:
            refused.append(error)

    return run


# The project's tasks, which a merge and an undo ask for once they know what they will write.
TASKS = "project_task.config"


def test_a_merge_keeps_what_is_saved_on_main_meanwhile(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    _tag(repo)
    branches.create_branch(repo, "work")
    first = repo.images.all()[0].image_id
    branches.write_branch(repo, "work", first, [_shape("box", "bus", 0)])
    refused: list[Exception] = []
    with _meanwhile(TASKS, lambda: _save(repo, first, ["unused"])):
        _later(lambda: merging.merge(repo, "work"), refused)()
    assert _filed(repo.annotations.of_image(first)).keys() == {"unused"}
    assert bool(refused) != (refs.head(repo) != refs.resolve(repo, "v1")[1])


def test_an_undo_keeps_what_is_saved_meanwhile(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    first = repo.images.all()[0].image_id
    with transaction() as conn:
        conn.execute(sa.insert(agent_session).values(id=repo.folder, user_id=1, channel="mcp"))
    held = {"image_id": first, "project_id": repo.project_id, "rows": repo.annotations.rows(first)}
    journal.append_entries(repo.folder, "journal", [held])
    _save(repo, first, ["bus"])
    after = {"image_id": first, "etag": etag(repo, first)}
    journal.append_entries(repo.folder, "journal_after", [after])
    with _meanwhile(TASKS, lambda: _save(repo, first, ["unused"])):
        undoing.undo_session(repo, repo.folder)
    assert _filed(repo.annotations.of_image(first)).keys() == {"unused"}


def test_an_undo_brings_back_a_videos_frame(tmp_path: Path) -> None:
    repo = _project(tmp_path, SetupType.VIDEO_DETECTION)
    video = repo.videos.add(VideoRecord(0, str(repo.videos_dir / "a.mp4"), "a.mp4", 4.0, 25.0, 100, 64, 48))
    assert video is not None
    with transaction() as conn:
        conn.execute(sa.insert(agent_session).values(id=repo.folder, user_id=1, channel="mcp"))
    saving.save_frame(repo, video, 3, [_shape("box", "car", 1)], user_id=1)
    frame = repo.videos.frame_image_id(video, 3)
    with acting_as(Actor(user_id=1, kind="agent", session_id=repo.folder)):
        saving.save_frame(repo, video, 3, [_shape("box", "bus", 2)], user_id=1)
    assert [a.origin for a in repo.annotations.of_image(frame)] == [f"agent:{repo.folder}"]
    assert undoing.undo_session(repo, repo.folder)["restored"] == [frame]
    assert _filed(repo.annotations.of_image(frame)).keys() == {"car"}


def test_of_two_first_commits_one_is_told_of_the_other(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    refused: list[Exception] = []
    first, second = (partial(committing.commit, repo, name) for name in ("First", "Second"))
    with _meanwhile("INSERT INTO dataset_commit", _later(first, refused)):
        _later(second, refused)()
    assert len(refused) == 1 and len(lineage.log(repo)) == 1
    assert refs.count_refs(repo)["commits"] == 1


@pytest.mark.parametrize("make", [refs.create_tag, branches.create_branch])
def test_a_name_goes_to_the_first_who_takes_it(
    tmp_path: Path, make: Callable[[ProjectRepository, str, str], object]
) -> None:
    repo = _project(tmp_path)
    old, new = (committing.commit(repo, name, allow_empty=True).sha for name in ("One", "Two"))
    refused: list[Exception] = []
    with _meanwhile("INSERT INTO dataset_ref", _later(lambda: make(repo, "name", old), refused)):
        _later(lambda: make(repo, "name", new), refused)()
    assert len(refused) == 1
    assert refs.get_ref(repo, "name").commit_sha == old


# --------------------------------------------------------------------- an id is used once
def test_a_new_task_does_not_get_the_objects_of_a_deleted_one(tmp_path: Path) -> None:
    repo = _two_tasks(tmp_path)
    first = repo.images.all()[0].image_id
    branches.create_branch(repo, "work")
    for record in repo.images.all():
        _save(repo.for_task("two"), record.image_id, [])
    gone = repo.tasks.named("two").task_id
    annotation_tasks.remove_task(repo, "two")
    annotation_tasks.add_task(repo, TaskCreate(key="three", type="box", classes=["bus"]))
    assert repo.tasks.named("three").task_id > gone
    assert _filed(reading.annotations_at(repo, first, "v1"))["bus"] == gone
    assert _classes(repo, "v1") == {"one": ["car", "bus"], "two": ["car", "bus"]}
    assert comparing.diff(repo, "v1", None)["summary"]["removed"] == 2
    branches.write_branch(repo.for_task("one"), "work", first, [])
    merging.merge(repo, "work", strategy="theirs")
    assert repo.for_task("three").annotations.of_image(first) == []


def test_an_undo_does_not_reach_an_image_added_since(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    last = max(repo.images.all(), key=lambda record: record.image_id)
    with transaction() as conn:
        conn.execute(sa.insert(agent_session).values(id=repo.folder, user_id=1, channel="mcp"))
    held = {
        "image_id": last.image_id,
        "project_id": repo.project_id,
        "rows": repo.annotations.rows(last.image_id),
    }
    journal.append_entries(repo.folder, "journal", [held])
    delete_images(repo, [last.image_id])
    repo.images.add([(str(repo.images_dir / "new.png"), 64, 48)])
    assert undoing.undo_session(repo, repo.folder)["restored"] == []


def test_an_undo_without_its_task_is_brought_to_date(tmp_path: Path) -> None:
    repo = _project(tmp_path)
    first = repo.images.all()[0].image_id
    with transaction() as conn:
        conn.execute(sa.insert(agent_session).values(id=repo.folder, user_id=1, channel="mcp"))
    rows = [{k: v for k, v in row.items() if k != "task_id"} for row in repo.annotations.rows(first)]
    held = {"image_id": first, "project_id": repo.project_id, "rows": rows}
    journal.append_entries(repo.folder, "journal", [held])
    bring_to_date()
    with connection() as conn:
        of_session = agent_message.c.session_id == repo.folder
        content = conn.execute(sa.select(agent_message.c.content).where(of_session)).scalar_one()
    assert {row["task_id"] for row in json.loads(content)["rows"]} == {repo.tasks.current().task_id}
    _save(repo, first, [])
    undoing.undo_session(repo, repo.folder)
    assert sorted(_filed(repo.annotations.of_image(first))) == ["bus", "car"]


# --------------------------------------------------------------------- the home of older commits
def _homes(repo: ProjectRepository) -> list[int | None]:
    with connection() as conn:
        mine = dataset_commit.c.project_id == repo.project_id
        found = sa.select(dataset_commit.c.home_task_id).where(mine).order_by(dataset_commit.c.id)
        return list(conn.execute(found).scalars())


def _back_and_forth(repo: ProjectRepository, *, meanwhile: Callable[[], object] = lambda: None) -> None:
    """Down to the beta and up again; only what the migration does with rows, as the tables are the suite's."""
    migration = import_module("visiofirm.db.migrations.versions.0026_commit_home")
    with transaction() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()
    meanwhile()
    bring_to_date()


def test_commits_are_read_after_going_back_and_up_again(tmp_path: Path) -> None:
    repo = _two_tasks(tmp_path)
    branches.create_branch(repo, "work")
    first = repo.images.all()[0].image_id
    branches.write_branch(repo.for_task("one"), "work", first, [_shape("box", "car", 2)])
    committing.commit(repo, "By the new code", branch="work")
    older = committing.commit(repo, "By an older version", allow_empty=True).sha
    as_an_older_version_stored_it(repo, older)
    bring_to_date()
    before = {ref: _filed(reading.annotations_at(repo, first, ref)) for ref in ("v1", "work", older)}
    _back_and_forth(repo)
    _back_and_forth(repo)
    after = {ref: _filed(reading.annotations_at(repo, first, ref)) for ref in ("v1", "work", older)}
    assert after == before and before[older] == before["v1"]
    assert _homes(repo)[-1] == repo.tasks.named("one").task_id


def test_a_home_that_was_known_stays_when_its_task_is_deleted_after_going_back(tmp_path: Path) -> None:
    repo = _two_tasks(tmp_path)
    one = repo.tasks.named("one").task_id
    first = repo.images.all()[0].image_id
    sha = refs.head(repo)
    as_an_older_version_stored_it(repo, sha)
    bring_to_date()
    _back_and_forth(repo, meanwhile=lambda: _without_the_oldest(repo))
    assert _homes(repo) == [one]
    assert _filed(reading.annotations_at(repo, first, "v1"))["car"] == one


@pytest.mark.parametrize("type_", ["box", "polygon"])
def test_a_key_used_again_is_not_the_task_that_was_deleted(tmp_path: Path, type_: str, caplog) -> None:
    repo = _two_tasks(tmp_path)
    sha = refs.head(repo)
    as_an_older_version_stored_it(repo, sha)
    _without_the_oldest(repo)
    annotation_tasks.add_task(repo, TaskCreate(key="one", type=type_, classes=["car"]))
    later = committing.commit(repo, "Since", allow_empty=True).sha
    as_an_older_version_stored_it(repo, later)
    bring_to_date()
    assert _homes(repo) == [None, repo.tasks.named("two").task_id]
    assert sha in caplog.text and later not in caplog.text
    with pytest.raises(ValidationFailed, match="task is not known"):
        reading.annotations_at(repo, repo.images.all()[0].image_id, "v1")


def test_a_type_changed_through_the_schema_is_another_task(tmp_path: Path) -> None:
    repo = _two_tasks(tmp_path)
    as_an_older_version_stored_it(repo, refs.head(repo))
    for record in repo.images.all():
        _save(repo.for_task("one"), record.image_id, [])
    document = read_schema(repo)
    changed = [t.model_copy(update={"type": "obb"}) if t.key == "one" else t for t in document.tasks]
    body = SchemaUpdate(document=document.model_copy(update={"tasks": changed}), confirm=True, strategy="map")
    apply_schema(repo, body, user_id=None)
    assert repo.tasks.named("one").type_key == "obb"
    bring_to_date()
    assert _homes(repo) == [None]


def test_an_archived_task_is_not_lost(tmp_path: Path) -> None:
    repo = _two_tasks(tmp_path)
    one = repo.tasks.named("one").task_id
    as_an_older_version_stored_it(repo, refs.head(repo))
    annotation_tasks.remove_task(repo, "one", archive=True)
    bring_to_date()
    assert _homes(repo) == [one]
