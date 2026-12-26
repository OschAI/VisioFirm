"""Changes of a project's tasks and classes beside another write: neither is lost, and nothing keeps an old name.

The second write starts in the middle of the first, right after a statement of it. Neither is given a
transaction here.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import between
from sqlalchemy import insert, select, update

from visiofirm.core.fields import AttributeDef, load_values
from visiofirm.db.engine import connection, get_engine, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import (
    annotation,
    annotation_save,
    annotation_set,
    project_class,
    project_task,
    timeline_item,
    users,
)
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.schemas.classes import ClassSchemaIn, TaskCreate, TaskUpdate
from visiofirm.schemas.labels import SchemaUpdate
from visiofirm.schemas.projects import AnnotationStyleConfig, ClassStyle
from visiofirm.services import annotation_tasks, class_schema, project_settings
from visiofirm.services.annotating import class_changes
from visiofirm.services.media.deletion import delete_images
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.versions import branches, committing, merging

READ_NAMES = "SELECT project_class.name"
STORED = "INSERT INTO annotation "
MOVED = "UPDATE project_class SET position"


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    """Three classes and two images, with a car on the first."""
    made = _project(tmp_path, SetupType.BOUNDING_BOX)
    made.classes.add(["car", "bus", "van"])
    made.images.add([(str(made.images_dir / f"i{n}.png"), 64, 48) for n in range(2)])
    _save(made, 0, ["car"])
    return made


def _project(tmp_path: Path, kind: SetupType) -> ProjectRepository:
    folder = tmp_path / f"Edits{uuid.uuid4().hex[:8]}"
    return ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())


def _boxes(labels: Sequence[str], attributes: str | None = None) -> list[Annotation]:
    return [
        Annotation(label, AnnotationKind.RECT, box=BBox(5.0 * n, 0, 4, 4), attributes=attributes)
        for n, label in enumerate(labels)
    ]


def _save(repo: ProjectRepository, image: int, labels: Sequence[str], attributes: str | None = None) -> None:
    image_id = repo.images.all()[image].image_id
    repo.annotations.replace(image_id, _boxes(labels, attributes), user_id=None, mark_reviewed=False)


def _labels(repo: ProjectRepository) -> list[str]:
    return sorted(a.label for found in repo.annotations.by_image().values() for a in found)


def _positions(repo: ProjectRepository) -> list[int]:
    statement = select(project_class.c.position).where(project_class.c.project_id == repo.project_id)
    with connection() as conn:
        return sorted(conn.execute(statement).scalars())


# ------------------------------------------------------------- a save under way
@pytest.mark.parametrize(
    ("edit", "left"),
    [
        (lambda repo: repo.classes.rename("car", "auto"), ["auto", "auto"]),
        (lambda repo: repo.classes.merge(["car"], "bus"), ["bus", "bus"]),
        (lambda repo: repo.classes.delete("car", delete_annotations=True), []),
    ],
    ids=["rename", "merge", "delete"],
)
def test_a_save_under_way_does_not_keep_the_old_class(
    repo: ProjectRepository, edit: Callable[[ProjectRepository], int], left: list[str]
) -> None:
    _, changed = between(lambda: _save(repo, 1, ["car"]), STORED, lambda: edit(repo))
    assert changed == 2
    assert _labels(repo) == left


def test_the_log_of_a_merge_has_an_image_saved_during_it(repo: ProjectRepository) -> None:
    if get_engine().dialect.name == "sqlite":
        pytest.skip("SQLite has one writer: that save comes after the merge")
    between(
        lambda: class_changes.merge_classes(repo, ["car"], "bus"),
        "SELECT DISTINCT annotation.image_id",
        lambda: _save(repo, 1, ["car"]),
    )
    assert _labels(repo) == ["bus", "bus"]
    logged = select(annotation_save.c.image_id, annotation_save.c.objects).where(
        annotation_save.c.image_id.in_([record.image_id for record in repo.images.all()])
    )
    with connection() as conn:
        assert sorted(conn.execute(logged).all()) == [(r.image_id, 1) for r in repo.images.all()]


def test_an_image_deleted_during_a_merge_waits_for_it(repo: ProjectRepository) -> None:
    _save(repo, 1, ["car"])
    first, second = (record.image_id for record in repo.images.all())
    merged, _ = between(
        lambda: class_changes.merge_classes(repo, ["car"], "bus"),
        "INSERT INTO annotation_save",
        lambda: delete_images(repo, [first]),
    )
    assert merged == 2
    assert [record.image_id for record in repo.images.all()] == [second]
    assert _logged([first, second]) == [second]


def test_a_merge_during_the_deletion_of_an_image_leaves_it_out(repo: ProjectRepository) -> None:
    _save(repo, 1, ["car"])
    first, second = (record.image_id for record in repo.images.all())
    _, merged = between(
        lambda: delete_images(repo, [first]),
        "DELETE FROM image",
        lambda: class_changes.merge_classes(repo, ["car"], "bus"),
    )
    assert merged == 1
    assert _labels(repo) == ["bus"]
    assert _logged([first, second]) == [second]


def test_a_merge_during_the_deletion_of_a_persons_set_leaves_it_out(repo: ProjectRepository) -> None:
    image_id = repo.images.all()[1].image_id
    with transaction() as conn:
        owner = conn.execute(select(users.c.id).limit(1)).scalar_one()
        made = conn.execute(insert(annotation_set).values(image_id=image_id, owner_id=owner))
        (set_id,) = made.inserted_primary_key
    car = Annotation("car", AnnotationKind.RECT, box=BBox(0, 0, 4, 4))
    repo.sets.replace(set_id, [car], status="draft")
    _, merged = between(
        lambda: repo.sets.delete(set_id),
        "DELETE FROM annotation_set",
        lambda: class_changes.merge_classes(repo, ["car"], "bus"),
    )
    assert merged == 1
    assert _logged([image_id]) == []


def _logged(image_ids: list[int]) -> list[int]:
    logged = select(annotation_save.c.image_id).where(annotation_save.c.image_id.in_(image_ids))
    with connection() as conn:
        return sorted(conn.execute(logged).scalars())


def test_a_class_somebody_just_used_is_not_deleted(repo: ProjectRepository) -> None:
    _save(repo, 0, [])
    with pytest.raises(ValidationFailed, match="still in use"):
        between(lambda: _save(repo, 1, ["car"]), STORED, lambda: repo.classes.delete("car"))
    assert "car" in repo.classes.names()


def test_values_saved_under_way_fit_the_new_attributes(repo: ProjectRepository) -> None:
    old = [AttributeDef(key="colour", type="text")]
    repo.classes.set_schema("car", attributes=old, skeleton=None)
    between(
        lambda: _save(repo, 1, ["car"], '{"colour":"red"}'),
        STORED,
        lambda: class_schema.set_class_schema(repo, "car", ClassSchemaIn(attributes=[])),
    )
    with connection() as conn:
        of_project = annotation.c.image_id.in_([record.image_id for record in repo.images.all()])
        assert set(conn.execute(select(annotation.c.attributes).where(of_project)).scalars()) == {None}


def test_a_task_somebody_is_saving_to_is_not_removed(repo: ProjectRepository) -> None:
    annotation_tasks.add_task(repo, TaskCreate(key="other", type="obb", classes=["car"]))
    task = repo.for_task("other")
    with pytest.raises(Conflict, match="holds annotations"):
        between(lambda: _save(task, 1, ["car"]), STORED, lambda: annotation_tasks.remove_task(repo, "other"))
    assert _labels(task) == ["car"]


# --------------------------------------------------------- two changes of classes
def test_a_class_is_added_during_a_rename_to_its_name(repo: ProjectRepository) -> None:
    _, added = between(
        lambda: repo.classes.rename("car", "auto"), READ_NAMES, lambda: repo.classes.add(["auto"])
    )
    assert added == 0
    assert repo.classes.names() == ["auto", "bus", "van"]


def test_a_class_renamed_during_its_merge_is_gone(repo: ProjectRepository) -> None:
    with pytest.raises(NotFound):
        between(
            lambda: repo.classes.merge(["car"], "bus"),
            READ_NAMES,
            lambda: repo.classes.rename("car", "auto"),
        )
    assert repo.classes.names() == ["bus", "van"]
    assert _labels(repo) == ["bus"]


def test_a_class_deleted_twice_is_missing_the_second_time(repo: ProjectRepository) -> None:
    with pytest.raises(NotFound):
        between(lambda: repo.classes.delete("bus"), READ_NAMES, lambda: repo.classes.delete("bus"))
    assert repo.classes.names() == ["car", "van"]


def test_two_orders_at_once_leave_the_second(repo: ProjectRepository) -> None:
    between(
        lambda: repo.classes.reorder(["van", "bus", "car"]),
        MOVED,
        lambda: repo.classes.reorder(["bus", "car", "van"]),
    )
    assert repo.classes.names() == ["bus", "car", "van"]
    assert _positions(repo) == [0, 1, 2]


def test_classes_added_at_once_do_not_share_a_place(repo: ProjectRepository) -> None:
    between(
        lambda: repo.classes.add(["tram"]),
        "max(project_class.position)",
        lambda: repo.classes.add(["bike"]),
    )
    assert repo.classes.names() == ["car", "bus", "van", "tram", "bike"]
    assert _positions(repo) == [0, 1, 2, 3, 4]


def test_a_classs_attributes_and_its_key_are_both_kept(repo: ProjectRepository) -> None:
    colour = AttributeDef(key="colour", type="text")
    between(
        lambda: class_schema.set_class_schema(repo, "car", ClassSchemaIn(attributes=[colour])),
        READ_NAMES,
        lambda: class_schema.set_class_schema(repo, "car", ClassSchemaIn(hotkey="c")),
    )
    schema = repo.classes.schema("car")
    assert ([defn.key for defn in schema.attributes], schema.hotkey) == (["colour"], "c")


def test_a_layout_changed_during_a_rename_follows_the_class(repo: ProjectRepository) -> None:
    project_settings.set_class_style(repo, "car", ClassStyle(stroke_color="#ff0000"))
    between(
        lambda: project_settings.set_style(repo, AnnotationStyleConfig(defaults=ClassStyle(stroke_width=5))),
        "SELECT project.id, ",
        lambda: repo.classes.rename("car", "auto"),
    )
    style = AnnotationStyleConfig.model_validate(repo.project.info().annotation_style)
    assert style.defaults.stroke_width == 5
    assert style.classes["auto"].stroke_color == "#ff0000" and "car" not in style.classes


# --------------------------------------------------------------------- tasks
def _task(key: str) -> TaskCreate:
    return TaskCreate(key=key, type="box", classes=["car"])


@pytest.fixture
def several(tmp_path: Path) -> ProjectRepository:
    made = _project(tmp_path, SetupType.MULTI_TASK)
    for key in ("one", "two"):
        annotation_tasks.add_task(made, _task(key))
    return made


def test_tasks_added_at_once_do_not_share_a_place(several: ProjectRepository) -> None:
    between(
        lambda: annotation_tasks.add_task(several, _task("three")),
        "max(project_task.position)",
        lambda: annotation_tasks.add_task(several, _task("four")),
    )
    assert [(task.key, task.position) for task in several.tasks.all()] == [
        ("one", 0),
        ("two", 1),
        ("three", 2),
        ("four", 3),
    ]


def test_one_of_two_last_tasks_stays(several: ProjectRepository) -> None:
    with pytest.raises(ValidationFailed, match="at least one task"):
        between(
            lambda: several.tasks.archive("one"),
            "FROM project_task",
            lambda: several.tasks.archive("two"),
        )
    assert [task.key for task in several.tasks.all()] == ["two"]


def test_two_shape_tasks_are_not_added_to_a_video_at_once(tmp_path: Path) -> None:
    repo = _project(tmp_path, SetupType.VIDEO_DETECTION)
    with transaction() as conn:  # a video project whose tasks are all still to come
        conn.execute(
            update(project_task)
            .where(project_task.c.project_id == repo.project_id)
            .values(type_key="event", key="moves")
        )
    with pytest.raises(ValidationFailed, match="one shape task"):
        between(
            lambda: annotation_tasks.add_task(repo, _task("one")),
            "FROM project_task",
            lambda: annotation_tasks.add_task(repo, _task("two")),
        )
    assert [task.key for task in repo.tasks.all()] == ["moves", "one"]


def test_tasks_moved_at_once_keep_one_place_each(several: ProjectRepository) -> None:
    annotation_tasks.add_task(several, _task("three"))
    between(
        lambda: annotation_tasks.update_task(several, "three", TaskUpdate(position=0)),
        "UPDATE project_task SET position",
        lambda: annotation_tasks.update_task(several, "one", TaskUpdate(position=2)),
    )
    assert [(t.key, t.position) for t in several.tasks.all()] == [("three", 0), ("two", 1), ("one", 2)]


# --------------------------------------------------------------- lock order
def test_a_branch_merged_during_a_rename_does_not_block_it(repo: ProjectRepository) -> None:
    committing.commit(repo, "First")
    branches.create_branch(repo, "work")
    task_id = repo.tasks.current().task_id
    brought = [Annotation("tram", AnnotationKind.RECT, box=BBox(0, 0, 4, 4), task_id=task_id)]
    branches.write_branch(repo, "work", repo.images.all()[1].image_id, brought)
    between(
        lambda: merging.merge(repo, "work"),
        STORED,
        lambda: repo.classes.rename("car", "auto"),
    )
    assert _labels(repo) == ["auto", "tram"]
    assert repo.classes.names() == ["auto", "bus", "van", "tram"]


def test_a_schema_document_applied_during_a_rename_does_not_block_it(repo: ProjectRepository) -> None:
    document = read_schema(repo)
    between(
        lambda: apply_schema(repo, SchemaUpdate(document=document, confirm=True)),
        "UPDATE project_class",
        lambda: repo.classes.rename("car", "auto"),
    )
    assert repo.classes.names() == ["auto", "bus", "van"]
    assert _labels(repo) == ["auto"]


# ------------------------------------------------------------ what follows a class
@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    """A video with a track of a car, and in a second task a moment called car too."""
    made = _project(tmp_path, SetupType.VIDEO_DETECTION)
    made.classes.add(["car"])
    annotation_tasks.add_task(made, TaskCreate(key="moves", type="event", classes=["car"]))
    video_id = made.videos.add(VideoRecord(0, str(made.videos_dir / "a.mp4"), "a.mp4", 1.0, 5.0, 5, 64, 48))
    made.tracks.create(video_id, "car", attributes='{"plate":"A"}')
    moment = {"task_id": made.tasks.named("moves").task_id, "kind": "event", "label": "car", "frame": 0}
    with transaction() as conn:
        conn.execute(insert(timeline_item).values(video_id=video_id, values='{"speed":3}', **moment))
    return made


def _tracks(repo: ProjectRepository) -> list[tuple[str, str | None]]:
    (record,) = repo.videos.all()
    return [(track.label, track.attributes) for track in repo.tracks.of_video(record.video_id)]


def test_a_change_in_one_task_leaves_the_tracks_of_another(clip: ProjectRepository) -> None:
    moves = clip.for_task("moves")
    assert moves.classes.reconcile("car", []) == 1  # the moment's value; the track's is another class's
    assert moves.classes.rename("car", "turn") == 1
    moves.classes.merge(["turn"], "stop")
    moves.classes.delete("stop", delete_annotations=True)
    assert _tracks(clip) == [("car", '{"plate":"A"}')]

    clip.classes.reconcile("car", [])
    clip.classes.rename("car", "auto")
    assert _tracks(clip) == [("auto", None)]


def test_a_class_that_a_schema_document_drops_takes_only_its_tasks_tracks(clip: ProjectRepository) -> None:
    def drop(task: str) -> None:
        document = read_schema(clip).model_dump(mode="json")
        [found] = [t for t in document["tasks"] if t["key"] == task]
        found["classes"] = []
        apply_schema(clip, SchemaUpdate(document=document, confirm=True, strategy="map"))

    drop("moves")
    assert _tracks(clip) == [("car", '{"plate":"A"}')]
    drop(clip.tasks.current().key)
    assert _tracks(clip) == []


def test_a_moment_may_lose_its_last_value(clip: ProjectRepository) -> None:
    moves = clip.for_task("moves")
    moves.classes.set_schema("car", attributes=[AttributeDef(key="speed", type="number")], skeleton=None)
    class_schema.set_class_schema(moves, "car", ClassSchemaIn(attributes=[]))
    with connection() as conn:
        task_id = moves.tasks.current().task_id
        stored = conn.execute(
            select(timeline_item.c["values"]).where(timeline_item.c.task_id == task_id)
        ).scalar_one()
    assert load_values(stored) == {}


def test_a_new_task_leaves_the_tracks_of_an_archived_one(clip: ProjectRepository) -> None:
    """A track names no task: its boxes do, and without any the classes of the tasks that draw."""
    (record,) = clip.videos.all()
    clip.videos.register_frames(record.video_id)
    track = clip.tracks.of_video(record.video_id)[0].track_id
    box = Annotation("car", AnnotationKind.RECT, box=BBox(0, 0, 4, 4), track_id=track)
    clip.annotations.replace(clip.images.all()[0].image_id, [box], user_id=None, mark_reviewed=False)
    clip.tracks.create(record.video_id, "car", attributes='{"plate":"B"}')  # nothing drawn yet
    stored = _tracks(clip)

    clip.tasks.archive(clip.tasks.current().key)
    annotation_tasks.add_task(clip, TaskCreate(key="second", type="box", classes=["car"]))
    second = clip.for_task("second")
    second.classes.reconcile("car", [])
    second.classes.rename("car", "truck")
    second.classes.delete("truck", delete_annotations=True)
    assert _tracks(clip) == stored
    annotation_tasks.remove_task(clip, "second")  # it holds no track either


def test_a_task_with_tracks_alone_holds_work(clip: ProjectRepository) -> None:
    key = clip.tasks.current().key
    assert clip.tasks.usage(key)["tracks"] == 1
    assert clip.tasks.usage("moves")["tracks"] == 0
    with pytest.raises(Conflict, match="holds annotations"):
        annotation_tasks.remove_task(clip, key)
    assert _tracks(clip) == [("car", '{"plate":"A"}')]


# ------------------------------------------------------------------ names and tasks
def test_a_class_never_gets_a_name_with_spaces_around_it(repo: ProjectRepository) -> None:
    _save(repo, 1, ["bus", "van"])
    assert class_changes.merge_classes(repo, ["bus"], "bus ") == 0
    assert class_changes.merge_classes(repo, ["van"], " bus ") == 1
    assert repo.classes.rename("car", " auto ") == 1
    assert repo.classes.add([" tram ", "tram"]) == 1
    assert repo.classes.names() == ["auto", "bus", "tram"]
    assert _labels(repo) == ["auto", "bus", "bus"]


@pytest.mark.parametrize(
    "change",
    [
        lambda repo: repo.classes.add(["tram", " "]),
        lambda repo: repo.classes.rename("car", " "),
        lambda repo: repo.classes.merge(["car"], " "),
    ],
    ids=["add", "rename", "merge"],
)
def test_a_class_needs_a_name(repo: ProjectRepository, change: Callable[[ProjectRepository], int]) -> None:
    with pytest.raises(ValidationFailed, match="needs a name"):
        change(repo)
    assert repo.classes.names() == ["car", "bus", "van"]


def test_a_schema_document_names_classes_without_spaces_around(repo: ProjectRepository) -> None:
    document = read_schema(repo).model_dump(mode="json")
    classes = document["tasks"][0]["classes"]
    classes.append(classes[0] | {"name": " tram ", "hotkey": None})
    apply_schema(repo, SchemaUpdate(document=document, confirm=True))
    assert repo.classes.names() == ["car", "bus", "van", "tram"]

    classes.append(classes[0] | {"name": " ", "hotkey": None})
    with pytest.raises(ValidationFailed, match="needs a name"):
        apply_schema(repo, SchemaUpdate(document=document, confirm=True))


def test_a_layout_stays_while_another_task_has_the_class(several: ProjectRepository) -> None:
    red = ClassStyle(stroke_color="#ff0000")
    project_settings.set_class_style(several, "car", red)

    def styles() -> dict[str, ClassStyle]:
        return AnnotationStyleConfig.model_validate(several.project.info().annotation_style).classes

    several.for_task("one").classes.rename("car", "auto")
    assert styles() == {"car": red, "auto": red}
    several.for_task("one").classes.delete("auto")
    assert styles() == {"car": red}
    several.for_task("two").classes.rename("car", "bus")
    assert styles() == {"bus": red}


def test_a_class_for_a_task_removed_meanwhile_is_refused(several: ProjectRepository) -> None:
    two = several.for_task("two")
    annotation_tasks.remove_task(several, "two")
    with pytest.raises(NotFound, match="Task not found"):
        two.classes.add(["bus"])
