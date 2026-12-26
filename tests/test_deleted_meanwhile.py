"""An image, a task or a column goes while somebody works with it, and images are given out by two at once.

What is saved is stored without what is gone, or refused with an answer that says so. A refusal changes nothing.
"""

from __future__ import annotations

import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import Write, between, race, refusals, tried
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from visiofirm.core import actor
from visiofirm.db import annotations
from visiofirm.db import workflow as rows
from visiofirm.db.agent_journal import append_entries
from visiofirm.db.annotation_rows import stored_as_written
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import connection
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.records import DepthRecord
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import column_value, project_column
from visiofirm.db.users import get_account_store
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import Conflict, NotFound, VisioFirmError
from visiofirm.schemas.batch import AnnotationBatch
from visiofirm.schemas.classes import TaskCreate
from visiofirm.schemas.comments import CommentCreate
from visiofirm.schemas.labels import ColumnCreate, ItemMetaPatch, ItemResponseSave
from visiofirm.schemas.workflow import ReviewDecision, SkipRequest
from visiofirm.services import (
    annotation_tasks,
    columns,
    comments,
    workflow,
)
from visiofirm.services.analytics import time_spent
from visiofirm.services.annotating import flagging, many, proposals, saving
from visiofirm.services.annotating.batch import save_batch
from visiofirm.services.media.deletion import delete_images
from visiofirm.services.responses import metadata, storing
from visiofirm.services.versions import branches, committing, policy

ROUNDS = 25  # tried with 200, on PostgreSQL


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    """Forty images and a column that counts their objects."""
    folder, kind = tmp_path / f"Gone{uuid.uuid4().hex[:8]}", SetupType.BOUNDING_BOX
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    made.classes.add(["car"])
    made.images.add([(str(made.images.path(f"i{n}.png")), 64, 48) for n in range(40)])
    _count(made)
    return made


def _count(repo: ProjectRepository) -> None:
    source = {"type": "count", "task": repo.tasks.all()[0].key}
    columns.create_column(
        repo, ColumnCreate.model_validate({"name": "Objects", "key": "n", "source": source})
    )


def _ids(repo: ProjectRepository) -> list[int]:
    return [record.image_id for record in repo.images.all()]


def _owner() -> tuple[int, str]:
    account = get_account_store().users()[0]
    return account.id, account.username


def _box(**more: int) -> Annotation:
    return Annotation("car", AnnotationKind.RECT, box=BBox(1, 1, 5, 5), **more)


def _open(repo: ProjectRepository) -> set[int]:
    """The images that somebody was given."""
    with connection() as conn:
        return set(rows.assignees(conn, repo.project_id, _ids(repo)))


# --------------------------------------------------------------- giving images out
def _assign(repo: ProjectRepository, image_ids: list[int]) -> Write:
    me, name = _owner()
    return lambda: workflow.assign_ids(repo, me, image_ids, to=[name])


def test_an_assignment_that_is_refused_changes_nothing(repo: ProjectRepository) -> None:
    images = _ids(repo)
    _assign(repo, images)()
    [gone, *left] = images
    delete_images(repo, [gone])
    with pytest.raises(NotFound):
        _assign(repo, images)()
    assert _open(repo) == set(left)


def test_an_image_deleted_while_it_is_given_out(repo: ProjectRepository) -> None:
    [gone, *left] = _ids(repo)
    _assign(repo, [gone, *left])()
    between(
        tried(_assign(repo, [gone, *left])),
        "DELETE FROM review_assignment",
        lambda: delete_images(repo, [gone]),
    )
    assert _open(repo) == set(left)


def test_images_given_out_by_two_at_once(repo: ProjectRepository) -> None:
    images = _ids(repo)
    for _ in range(12):
        assert not refusals(race(_assign(repo, images), _assign(repo, images[::-1])))
    assert _open(repo) == set(images)


def test_a_rejection_that_is_refused_changes_nothing(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    me, name = _owner()
    [image_id, *_others] = _ids(repo)
    _assign(repo, [image_id])()
    rows.mark_submitted(repo.project_id, [image_id], me, "submitted")

    def refused(*_: object) -> None:
        raise Conflict("Somebody else was faster")

    monkeypatch.setattr(rows, "assign", refused)
    decision = ReviewDecision(decision="reject", comment="Too wide", assignee=name)
    with pytest.raises(Conflict):
        workflow.review(repo, image_id, me, decision)
    assert workflow.task(repo, image_id, me).stage == "submitted"
    assert not comments.list_for_image(image_id, me)
    assert _open(repo) == {image_id}


# --------------------------------------------------------------- an image that goes
def _comment(repo: ProjectRepository, image_id: int) -> object:
    return comments.create(repo, image_id, _owner()[0], CommentCreate(body="Look"))


def _claim(repo: ProjectRepository, image_id: int) -> object:
    return workflow.claim(repo, image_id, _owner()[0])


def _skip(repo: ProjectRepository, image_id: int) -> object:
    return workflow.skip(repo, image_id, _owner()[0], SkipRequest(reason="Dark"))


def _review(repo: ProjectRepository, image_id: int) -> object:
    return workflow.review(repo, image_id, _owner()[0], ReviewDecision(decision="reject", comment="Too wide"))


def _assign_one(repo: ProjectRepository, image_id: int) -> object:
    return _assign(repo, [image_id])()


def _soon(write: Write, step: int, *, pause: float = 0.002) -> Write:
    """The same a moment later, another one each round: who comes first changes."""

    def run() -> object:
        time.sleep(step % 7 * pause)
        return write()

    return run


def _code(result: object) -> int:
    return result.status_code if isinstance(result, VisioFirmError) else 200


@pytest.mark.parametrize("work", [_comment, _claim, _skip, _review])
def test_an_image_deleted_while_somebody_works_on_it(
    repo: ProjectRepository, work: Callable[[ProjectRepository, int], object]
) -> None:
    [image_id, *_others] = _ids(repo)
    rows.set_stage(repo.project_id, [image_id], "submitted" if work is _review else "new")
    # After the first look at the image, whatever it is.
    done, _ = between(
        tried(lambda: work(repo, image_id)), "FROM image", lambda: delete_images(repo, [image_id])
    )
    assert not isinstance(done, VisioFirmError) or done.status_code in (404, 409), done
    assert image_id not in _ids(repo)


@pytest.mark.parametrize("work", [_comment, _claim, _assign_one])
def test_an_image_deleted_at_the_same_moment(
    repo: ProjectRepository, work: Callable[[ProjectRepository, int], object]
) -> None:
    ends = Counter[int]()
    for number in range(ROUNDS):
        repo.images.add([(str(repo.images.path(f"r{number}.png")), 64, 48)])
        image_id = repo.images.named(f"r{number}.png").image_id
        done, deleted = race(
            _soon(partial(work, repo, image_id), number // 7),
            _soon(partial(delete_images, repo, [image_id]), number, pause=0.01),
        )
        assert not refusals([deleted])
        ends[_code(done)] += 1
    assert set(ends) == {200, 404}, ends


def test_a_reply_to_a_comment_that_is_deleted(repo: ProjectRepository) -> None:
    me = _owner()[0]
    [image_id, *_others] = _ids(repo)
    asked = comments.create(repo, image_id, me, CommentCreate(body="Look")).id
    reply = partial(comments.create, repo, image_id, me, CommentCreate(body="Yes", parent_id=asked))
    between(tried(reply), "FROM image_comment", lambda: comments.remove(repo, asked, me))
    assert not comments.list_for_image(image_id, me)


def _flag(repo: ProjectRepository, image_id: int) -> object:
    return flagging.flag(repo, image_id, "Dark")


def _time(repo: ProjectRepository, image_id: int) -> object:
    return time_spent.log_time(repo, "i0.png", _owner()[0], 3.0)


def _depth(repo: ProjectRepository, image_id: int) -> object:
    repo.images.get(image_id)
    return repo.depth.save(DepthRecord(image_id, "d.png", "m", 0.0, 1.0, 64, 48))


def _on_a_branch(repo: ProjectRepository, image_id: int) -> object:
    return branches.write_branch(repo, "side", image_id, [_box()])


@pytest.mark.parametrize("work", [_flag, _time, _depth, _on_a_branch])
def test_what_else_names_an_image_that_is_deleted(
    repo: ProjectRepository, work: Callable[[ProjectRepository, int], object]
) -> None:
    [image_id, *_others] = _ids(repo)
    if work is _on_a_branch:
        saving.save_annotations(repo, image_id, [_box()], mark_reviewed=False)
        committing.commit(repo, "one")
        branches.create_branch(repo, "side")
    done, _ = between(
        tried(lambda: work(repo, image_id)), "FROM image", lambda: delete_images(repo, [image_id])
    )
    assert not isinstance(done, VisioFirmError) or isinstance(done, NotFound), done


# ------------------------------------------------------------- a task or a column that goes
def test_a_task_removed_at_the_same_moment(repo: ProjectRepository) -> None:
    [image_id, *_others] = _ids(repo)
    ends = Counter[tuple[int, int]]()
    for number in range(ROUNDS):
        task = annotation_tasks.add_task(repo, TaskCreate(key=f"t{number}", type="box", classes=["car"]))
        box = _box(task_id=repo.tasks.named(task.key).task_id)
        propose = replace(box, confidence=0.5)

        def save(box: Annotation = box) -> object:
            return saving.save_annotations(repo, image_id, [box], mark_reviewed=False)

        def predict(box: Annotation = propose) -> object:
            return proposals.put_predictions(repo, image_id, [box])

        results = race(
            _soon(predict if number % 2 else save, number // 7),
            _soon(partial(repo.tasks.remove, task.key), number),
        )
        ends[_code(results[0]), _code(results[1])] += 1
        many.clear(repo, AnnotationScope(image_ids=[image_id]))
    assert set(ends) <= {(200, 409), (404, 200)}, ends
    assert len(ends) == 2, f"only one of the two ever came first: {ends}"


def test_an_event_of_a_task_that_is_removed(tmp_path: Path) -> None:
    clip = _clip(tmp_path)
    video = clip.videos.all()[0].video_id
    annotation_tasks.add_task(clip, TaskCreate(key="moments", type="event", classes=["start"]))
    answer = ItemResponseSave.model_validate({"events": [{"task": "moments", "label": "start", "frame": 1}]})
    results = between(
        tried(lambda: storing.save_response(clip, video, answer)),
        "FROM item_response",
        tried(lambda: clip.tasks.remove("moments")),
    )
    assert [_code(result) for result in results] in ([200, 409], [404, 200])


def _clip(tmp_path: Path) -> ProjectRepository:
    folder, kind = tmp_path / f"Clip{uuid.uuid4().hex[:8]}", SetupType.VIDEO_DETECTION
    made = ProjectRepository.create(folder, name=folder.name, setup_type=kind, org_id=ensure_organisation())
    made.videos.add(VideoRecord(0, str(folder / "clip.mp4"), "clip.mp4", 1.0, 5.0, 5, 64, 48))
    return made


def test_a_task_removed_while_an_object_of_it_is_saved(repo: ProjectRepository) -> None:
    task = annotation_tasks.add_task(repo, TaskCreate(key="more", type="box", classes=["car"]))
    task_id = repo.tasks.named(task.key).task_id
    [image_id, *_others] = _ids(repo)

    def save() -> object:
        return saving.save_annotations(repo, image_id, [_box(task_id=task_id)], mark_reviewed=False)

    saved, removed = between(tried(save), "DELETE FROM annotation", tried(lambda: repo.tasks.remove("more")))
    [refused] = refusals([saved, removed])
    assert isinstance(refused, (Conflict, NotFound)), refused
    kept = [a for a in repo.annotations.of_image(image_id) if a.task_id == task_id]
    assert bool(kept) is (refused is removed)


def test_a_column_deleted_while_an_image_is_saved(repo: ProjectRepository) -> None:
    """The image is saved, without the value."""
    [image_id, other, *_others] = _ids(repo)

    def save() -> object:
        return saving.save_annotations(repo, image_id, [_box()], mark_reviewed=False)

    def note() -> object:
        return metadata.patch_meta(repo, other, ItemMetaPatch(meta={"camera": "left"}))

    for write in (save, note):
        between(write, "DELETE FROM column_value", lambda: columns.delete_column(repo, "n"))
        between(write, "FROM project_column", lambda: _count(repo))
    for _ in range(12):
        assert not refusals(race(save, lambda: columns.delete_column(repo, "n")))
        _count(repo)


def test_an_image_deleted_while_the_columns_are_worked_out(repo: ProjectRepository) -> None:
    [_first, gone, *left] = _ids(repo)
    between(lambda: columns.recompute_all(repo), "SELECT image.id", lambda: delete_images(repo, [gone]))
    counted = select(func.count()).select_from(column_value.join(project_column))
    with connection() as conn:
        found = conn.execute(counted.where(project_column.c.project_id == repo.project_id))
        assert found.scalar_one() == len(left) + 1


# --------------------------------------------------------------- a project that goes
def test_a_project_deleted_while_an_image_is_saved(repo: ProjectRepository) -> None:
    """Whoever deletes it waits for the save; whoever saves next is told that it is gone."""
    [image_id, *_others] = _ids(repo)

    def save() -> object:
        return saving.save_annotations(repo, image_id, [_box()], mark_reviewed=False)

    with actor.acting_as(actor.for_user(_owner()[0])):
        results = between(tried(save), "DELETE FROM annotation", tried(repo.delete))
    assert not refusals(list(results))
    with pytest.raises(NotFound):
        repo.tasks.current()


def test_two_people_save_the_same_images_to_their_branches(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In opposite orders: neither has to give way."""
    monkeypatch.setattr(policy, "require_feature", lambda *_: None)
    saving.save_annotations(repo, _ids(repo)[0], [_box()], mark_reviewed=False)
    committing.commit(repo, "one")
    names = [f"i{n}.png" for n in range(6)]

    def batch(branch: str, images: list[str]) -> Write:
        branches.create_branch(repo, branch)
        sent = {image: [{"label": "car", "bbox": [1, 1, 5, 5]}] for image in images}
        body = AnnotationBatch.model_validate({"annotations": sent, "ref": branch})
        return tried(lambda: save_batch(repo, body))

    mine, theirs = batch("mine", names), batch("theirs", names[::-1])
    assert not refusals(list(between(mine, "INSERT INTO branch_entry", theirs)))


def test_images_added_to_a_project_that_is_deleted(repo: ProjectRepository) -> None:
    repo.delete()
    with pytest.raises(NotFound):
        repo.images.add([(str(repo.images.path("late.png")), 64, 48)])


def test_a_wrong_id_of_ours_is_an_incident(repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch) -> None:
    """It is no colleague's deletion, and is not told as one."""

    def wrong(item: Annotation, run_id: str | None) -> dict[str, object]:
        return {**stored_as_written(item, run_id), "task_id": 999_999_999}

    monkeypatch.setattr(annotations, "stored_as_written", wrong)
    save = partial(saving.save_annotations, repo, _ids(repo)[0], [_box()], mark_reviewed=False)
    with pytest.raises(IntegrityError, match="(?i)foreign key"):
        save()


def test_the_same_images_uploaded_by_two_in_another_order(repo: ProjectRepository) -> None:
    for number in range(12):
        names = [(str(repo.images.path(f"{number}-{n}.png")), 64, 48) for n in range(300)]
        both = [partial(repo.images.add, names), partial(repo.images.add, names[::-1])]
        assert not refusals(race(*both))


def test_only_a_member_is_given_images(repo: ProjectRepository) -> None:
    """The owner is one, which the tests above rest on."""
    assert get_organisation_store().role_in(ensure_organisation(), _owner()[0]) is Role.OWNER


def test_nothing_is_added_to_a_conversation_that_was_deleted(repo: ProjectRepository) -> None:
    with pytest.raises(NotFound, match="session"):
        append_entries("gone", "user", [{"text": "hello"}])
