"""Two people, or a person and a job, writing one image at once: each order of the two, on real threads.

``between`` starts the second write inside the first, right after a statement of it. ``_race`` lets both go at the
same moment, many times. Neither may lose what the other stored, and none is refused because of a deadlock.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import Write, between, race, refusals, tried
from sqlalchemy import create_engine, insert

from visiofirm.core.fields import AttributeDef
from visiofirm.db import engine
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.db.tables import users
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import NotFound, PreconditionFailed, ValidationFailed
from visiofirm.schemas.classes import ClassSchemaIn, TaskCreate
from visiofirm.schemas.labels import ColumnCreate, ItemResponseSave, SchemaUpdate
from visiofirm.schemas.projects import PreannotationDefaults, ProjectSettingsUpdate
from visiofirm.schemas.tracks import TrackCreate, TrackUpdate
from visiofirm.services import (
    annotation_sets,
    annotation_tasks,
    class_schema,
    columns,
    project_settings,
    runs,
    video_tracks,
)
from visiofirm.services.annotating import class_changes, many, proposals, saving, single
from visiofirm.services.etags import etag
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses import answers, storing

ROUNDS = 12


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    """Two images, a column worked out from the labels, a car a person drew and a bus a model proposes."""
    made = _project(tmp_path, SetupType.BOUNDING_BOX)
    made.images.add([(str(made.images.path(f"i{n}.png")), 64, 48) for n in range(2)])
    for image_id in _ids(made):
        made.annotations.replace(image_id, [_box("car")], user_id=None, mark_reviewed=False)
        made.predictions.put({image_id: [_box("bus", 0.5)]})
    return made


@pytest.fixture
def noted(repo: ProjectRepository) -> ProjectRepository:
    """The same, and every image asks for a note."""
    note = AttributeDef(key="note", type="text")
    document = read_schema(repo).model_copy(update={"fields": [note]})
    apply_schema(repo, SchemaUpdate(document=document, confirm=True))
    return repo


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    made = _project(tmp_path, SetupType.VIDEO_DETECTION)
    path = str(made.root / "clip.mp4")
    video_id = made.videos.add(VideoRecord(0, path, "clip.mp4", 1.0, 5.0, 5, 64, 48))
    assert video_id is not None
    for number in range(3):
        made.videos.frame_image_id(video_id, number)
    return made


def _project(tmp_path: Path, kind: SetupType) -> ProjectRepository:
    folder = tmp_path / f"Both{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    made.classes.add(["car", "bus", "van"])
    count = {"type": "count", "task": made.tasks.all()[0].key}
    columns.create_column(made, ColumnCreate.model_validate({"name": "Objects", "source": count}))
    return made


def _box(label: str, confidence: float | None = None, x: float = 1, **more: int) -> Annotation:
    return Annotation(label, AnnotationKind.RECT, box=BBox(x, 1, 5, 5), confidence=confidence, **more)


def _ids(repo: ProjectRepository) -> list[int]:
    return [record.image_id for record in repo.images.all()]


def _person() -> int:
    name = f"p{uuid.uuid4().hex[:10]}"
    person = {"first_name": "P", "last_name": "Q", "username": name, "email": f"{name}@x.local"}
    with transaction() as conn:
        made = insert(users).values(**person, password_hash="-", company="").returning(users.c.id)
        return conn.execute(made).scalar_one()


# ------------------------------------------------------------------------- If-Match
def _whole(repo: ProjectRepository, tag: str, label: str) -> Write:
    image_id = _ids(repo)[0]
    return lambda: saving.save_annotations(repo, image_id, [_box(label)], mark_reviewed=False, if_match=tag)


def _proposed(repo: ProjectRepository, tag: str, label: str) -> Write:
    return lambda: proposals.put_predictions(repo, _ids(repo)[0], [_box(label, 0.4)], if_match=tag)


def _patched(repo: ProjectRepository, tag: str, label: str) -> Write:
    drawn = repo.annotations.of_image(_ids(repo)[0], predictions=False)[0].annotation_id
    assert drawn is not None
    return lambda: single.patch_annotation(repo, drawn, {"label": label}, if_match=tag)


def _deleted(repo: ProjectRepository, tag: str, _label: str) -> Write:
    proposed = repo.annotations.of_image(_ids(repo)[0], predictions=True)[0].annotation_id
    assert proposed is not None
    return lambda: single.delete_annotation(repo, proposed, if_match=tag)


WRITES = [_whole, _proposed, _patched, _deleted]


@pytest.mark.parametrize("second", WRITES)
@pytest.mark.parametrize("first", WRITES)
def test_one_of_two_writes_with_the_same_tag_wins(
    repo: ProjectRepository,
    first: Callable[[ProjectRepository, str, str], Write],
    second: Callable[[ProjectRepository, str, str], Write],
) -> None:
    tag = etag(repo, _ids(repo)[0])
    results = between(
        tried(first(repo, tag, "bus")), "FROM annotation WHERE", tried(second(repo, tag, "van"))
    )
    [stale] = refusals(list(results))
    assert isinstance(stale, PreconditionFailed), stale


def test_one_of_two_writes_with_the_same_tag_wins_whenever_they_start(repo: ProjectRepository) -> None:
    for number in range(ROUNDS):
        tag = etag(repo, _ids(repo)[0])
        one, other = WRITES[number % 2], WRITES[number // 2 % 2]
        [stale] = refusals(race(one(repo, tag, "bus"), other(repo, tag, "van")))
        assert isinstance(stale, PreconditionFailed), stale
        _whole(repo, "*", "car")()


def test_a_save_gives_the_tag_of_what_it_stored(repo: ProjectRepository) -> None:
    """Not that of what somebody else stored right after it, which its sender has never seen."""
    image_id = _ids(repo)[0]
    for _ in range(ROUNDS):
        given = race(_whole(repo, "*", "bus"), _whole(repo, "*", "van"))
        tags = {label: result[1] for label, result in zip(("bus", "van"), given, strict=True)}  # type: ignore[index]
        [kept] = repo.annotations.of_image(image_id)
        other = "van" if kept.label == "bus" else "bus"
        assert tags[kept.label] == etag(repo, image_id) != tags[other]


# -------------------------------------------------------------------------- answers
def _answer(repo: ProjectRepository, item_id: int, note: str, tag: str | None = None) -> Write:
    body = ItemResponseSave(values={"note": note})
    return lambda: storing.save_response(repo, item_id, body, if_match=tag)


@pytest.mark.parametrize("answered", [False, True])
def test_one_of_two_answers_with_the_same_tag_wins(noted: ProjectRepository, answered: bool) -> None:
    first, second = _ids(noted)
    if answered:
        _answer(noted, first, "before")()
        _answer(noted, second, "before")()

    def both(image_id: int) -> tuple[Write, Write]:
        tag = answers.get_response(noted, image_id).etag
        return tried(_answer(noted, image_id, "one", tag)), tried(_answer(noted, image_id, "two", tag))

    one, two = both(first)
    for results in (list(between(one, "FROM item_response", two)), race(*both(second))):
        [stale] = refusals(results)
        assert isinstance(stale, PreconditionFailed), stale


def test_two_first_answers_without_a_tag_are_both_taken(noted: ProjectRepository) -> None:
    first, second = _ids(noted)
    between(_answer(noted, first, "one"), "FROM item_response", _answer(noted, first, "two"))
    assert answers.get_response(noted, first).values == {"note": "two"}
    assert not refusals(race(_answer(noted, second, "one"), _answer(noted, second, "two")))


# ------------------------------------------------------------------- one order of locks
def _set(repo: ProjectRepository, owner: int, image: int = 0) -> int:
    return annotation_sets.create_set(repo, _ids(repo)[image], owner, "blank").id


def test_answers_do_not_wait_for_a_second_connection(
    noted: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a save reads under its lock goes over the connection that has it: else those waiting take the last ones."""
    small = partial(create_engine, pool_size=2, max_overflow=0, pool_timeout=20)
    monkeypatch.setattr(engine, "create_engine", lambda url, **given: small(url, **_without_pool(given)))
    engine.dispose()
    [item, *_others] = _ids(noted)
    save = partial(storing.save_response, noted, item, ItemResponseSave(values={"note": "x"}))
    try:
        with ThreadPoolExecutor(30) as threads:
            saved = [future.result(timeout=60) for future in [threads.submit(save) for _ in range(30)]]
    finally:
        monkeypatch.undo()
        engine.dispose()
    assert [one.values for one in saved] == [{"note": "x"}] * 30


def _without_pool(given: dict[str, object]) -> dict[str, object]:
    return {name: value for name, value in given.items() if name not in ("pool_size", "max_overflow")}


def test_two_settings_of_one_card_changed_at_once_both_stand(repo: ProjectRepository) -> None:
    def change(**settings: float) -> Callable[[], None]:
        sent = ProjectSettingsUpdate(preannotation=PreannotationDefaults.model_validate(settings))
        return lambda: project_settings.update(repo, 1, sent)

    between(change(box_threshold=0.5), "FROM platform_setting", change(review_threshold=0.7))
    now = project_settings.preannotation_defaults(repo)
    assert (now.box_threshold, now.review_threshold) == (0.5, 0.7)


def test_two_saves_of_a_persons_set_keep_one(repo: ProjectRepository) -> None:
    owner = _person()
    set_id = _set(repo, owner)

    def save(label: str) -> Write:
        drawn = [_box(label), _box(label, x=20)]
        return lambda: annotation_sets.save_set(repo, set_id, owner, drawn, submit=False)

    between(save("car"), "DELETE FROM set_annotation", save("bus"))
    assert [a.label for a in repo.sets.objects(set_id)] == ["bus", "bus"]
    for _ in range(ROUNDS):
        assert not refusals(race(save("car"), save("van")))
        assert len({a.label for a in repo.sets.objects(set_id)}) == 1
        assert len(repo.sets.objects(set_id)) == 2


def _change_class(repo: ProjectRepository, how: str) -> Write:
    """A class edit that is undone at once, so that it can be repeated."""

    def rename() -> None:
        repo.classes.rename("car", "tram")
        repo.classes.rename("tram", "car")

    def merge() -> None:
        repo.classes.add(["cab"])
        class_changes.merge_classes(repo, ["cab"], "car")

    return rename if how == "rename" else merge


@pytest.mark.parametrize("how", ["rename", "merge"])
def test_a_set_and_a_class_change_at_once(repo: ProjectRepository, how: str) -> None:
    owner = _person()
    set_id = _set(repo, owner)

    def save() -> None:
        annotation_sets.save_set(repo, set_id, owner, [_box("bus")], submit=True)

    def remove() -> None:
        annotation_sets.delete_set(repo, set_id, owner)

    change = _change_class(repo, how)
    between(save, "DELETE FROM set_annotation", change)
    between(change, "UPDATE project_class" if how == "rename" else "UPDATE set_annotation", save)
    for _ in range(ROUNDS):
        assert not refusals(race(save, change))
    between(remove, "DELETE FROM annotation_set", change)
    for _ in range(ROUNDS):
        set_id = _set(repo, owner)
        save()
        assert not refusals(race(remove, change))


def test_a_track_and_a_class_change_at_once(clip: ProjectRepository) -> None:
    video = clip.videos.all()[0].video_id
    track = video_tracks.create_track(clip, video, TrackCreate(label="car")).id
    for number in range(3):
        saving.save_frame(clip, video, number, [_box("car", track_id=track)], user_id=_person())

    def relabel() -> None:
        now = clip.tracks.get(track).label
        video_tracks.update_track(clip, track, TrackUpdate(label="bus" if now != "bus" else "van"))

    def rename() -> None:
        clip.classes.rename("car", "tram")
        clip.classes.rename("tram", "car")

    between(relabel, "UPDATE video_track", rename)
    between(rename, "UPDATE annotation", relabel)
    for _ in range(ROUNDS):
        assert not refusals(race(relabel, rename))
        assert {a.label for a in clip.annotations.matching()} == {clip.tracks.get(track).label}


def test_an_answer_and_a_models_proposals_at_once(clip: ProjectRepository) -> None:
    """Both change the video and the counts of the run."""
    video = clip.videos.all()[0].video_id
    [image_id, *_] = _ids(clip)
    moments = annotation_tasks.add_task(clip, TaskCreate(key="moments", type="event", classes=["start"]))
    run = runs.create_run(clip, kind="detect", model="m")
    event = {"task": moments.key, "label": "start", "frame": 1, "confidence": 0.5}
    answer = ItemResponseSave.model_validate({"events": [event], "run_id": run.id})

    def say() -> None:
        storing.save_response(clip, video, answer)

    def propose() -> None:
        proposals.store_predictions(clip, {image_id: [_box("car", 0.5)]}, origin="model:m", run_id=run.id)

    between(say, "UPDATE prediction_run", propose)
    between(propose, "INSERT INTO run_prediction", say)
    for _ in range(ROUNDS):
        assert not refusals(race(say, propose))
    assert get_run(clip.project_scope, run.id).by_class == {"car": 1, "start": 1}


def test_proposals_of_two_runs_replaced_at_once(repo: ProjectRepository) -> None:
    named = [runs.create_run(repo, kind="detect", model=name) for name in ("a", "b")]
    images = _ids(repo)

    def store(image: int, order: int) -> Write:
        def write() -> None:
            for run in named[::order]:
                repo.predictions.put({images[image]: [_box("car", 0.5)]}, run_id=run.id)
            repo.predictions.put({images[image]: []}, replace=True)

        return write

    for _ in range(ROUNDS):
        assert not refusals(race(store(0, 1), store(1, -1)))
    for run in named:
        assert get_run(repo.project_scope, run.id).prediction_count == 0


def test_bulk_changes_beside_a_save(repo: ProjectRepository) -> None:
    """Of every pair, the later one works on what the earlier one left."""
    image_id = _ids(repo)[0]

    def save() -> None:
        saving.save_annotations(
            repo, image_id, [_box("car"), _box("bus", 0.5)], mark_reviewed=False, keep_predictions=True
        )

    changes: list[Write] = [
        lambda: proposals.accept(repo, AnnotationScope()),
        lambda: proposals.discard(repo, AnnotationScope()),
        lambda: many.relabel_many(repo, "van", AnnotationScope()),
        lambda: many.delete_many(repo, AnnotationScope()),
        lambda: many.clear(repo, AnnotationScope()),
    ]

    def there() -> set[tuple[str, bool]]:
        return {(a.label, a.is_prediction) for a in repo.annotations.of_image(image_id)}

    save()
    saved = there()
    for change in changes:
        save()
        change()
        changed_after = there()
        save()
        between(change, "FROM annotation WHERE", save)
        assert there() in (saved, changed_after)
        save()
        between(change, "UPDATE image SET", save)
        assert there() == saved
        for _ in range(3):
            assert not refusals(race(change, save))


def test_what_is_accepted_is_what_was_checked(repo: ProjectRepository) -> None:
    line = AttributeDef(key="line", type="text", required=True)
    class_schema.set_class_schema(repo, "bus", ClassSchemaIn(attributes=[line]))
    image_id, other = _ids(repo)
    repo.predictions.discard()
    filled = Annotation(
        "bus", AnnotationKind.RECT, box=BBox(1, 1, 5, 5), confidence=0.5, attributes='{"line":"7"}'
    )
    repo.predictions.put({image_id: [filled]})

    def empty() -> None:
        repo.predictions.put({image_id: []}, replace=True)
        repo.predictions.put({image_id: [_box("bus", 0.9)]})

    accept = tried(lambda: proposals.accept(repo, AnnotationScope(image_ids=[image_id, other])))
    between(accept, "FROM project_class", empty)
    accepted = [a for a in repo.annotations.of_image(image_id, predictions=False) if a.label == "bus"]
    assert all(a.attributes for a in accepted)
    refused = accept()
    assert isinstance(refused, ValidationFailed) and "line" in str(refused)


def test_an_annotation_deleted_meanwhile_is_not_changed(repo: ProjectRepository) -> None:
    drawn = repo.annotations.of_image(_ids(repo)[0], predictions=False)[0].annotation_id
    assert drawn is not None
    _, second = between(
        lambda: single.delete_annotation(repo, drawn),
        "DELETE FROM annotation",
        tried(lambda: single.patch_annotation(repo, drawn, {"label": "van"})),
    )
    assert isinstance(second, NotFound)


# ------------------------------------------------------------- answers read in several steps
def test_a_task_added_meanwhile_is_listed_with_its_classes(tmp_path: Path) -> None:
    folder = tmp_path / f"Tasks{uuid.uuid4().hex[:8]}"
    project = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.MULTI_TASK, org_id=ensure_organisation()
    )
    annotation_tasks.add_task(project, TaskCreate(key="first", type="box", classes=["car"]))
    for number, read in enumerate(("FROM project_class", "FROM project_task"), start=1):
        wanted = TaskCreate(key=f"more{number}", type="box", classes=["car"])
        listed, _ = between(
            lambda: annotation_tasks.list_tasks(project),
            read,
            lambda w=wanted: annotation_tasks.add_task(project, w),
        )
        assert all(task.classes for task in listed), [(t.key, t.classes) for t in listed]
