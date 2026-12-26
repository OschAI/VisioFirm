"""One project's scope: the copies bound to a task see that task, and share what waits for the end of a block."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from pathlib import Path

import pytest
from conftest import ensure_organisation
from sqlalchemy import Connection, insert, select

from visiofirm.db.columns import stored
from visiofirm.db.columns.items import ItemKind
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, column_value, timeline_item
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.schemas.classes import TaskCreate
from visiofirm.schemas.labels import ColumnCreate
from visiofirm.services import annotation_tasks, columns


def _cars(count: int) -> list[Annotation]:
    boxes = [BBox(4.0 * i, 0.0, 3.0, 3.0) for i in range(count)]
    return [Annotation(kind=AnnotationKind.RECT, label="car", box=box) for box in boxes]


def _save(repo: ProjectRepository, image_id: int, count: int) -> None:
    repo.annotations.replace(image_id, _cars(count), user_id=None, mark_reviewed=False)


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    """Two tasks with the class car, three images, and a column that counts the cars of the task ``near``."""
    folder = tmp_path / f"Scoped{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.MULTI_TASK, org_id=ensure_organisation()
    )
    for key in ("near", "far"):
        annotation_tasks.add_task(made, TaskCreate(key=key, type="box", classes=["car"]))
    made.images.add([(str(made.images_dir / f"i{n}.png"), 64, 48) for n in range(3)])
    source = {"type": "count", "task": "near", "class": "car"}
    body = ColumnCreate.model_validate({"key": "cars", "name": "Cars", "source": source})
    columns.create_column(made, body)
    return made


def _watch(monkeypatch: pytest.MonkeyPatch) -> list[list[int]]:
    """The images, or videos, of each refresh from now on."""
    calls: list[list[int]] = []
    refresh = stored.refresh_values

    def counted(conn: Connection, scope: ProjectScope, kind: ItemKind, ids: Sequence[int]) -> None:
        calls.append(list(ids))
        refresh(conn, scope, kind, ids)

    monkeypatch.setattr(stored, "refresh_values", counted)
    return calls


@pytest.fixture
def refreshed(repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch) -> list[list[int]]:
    """The images of each refresh, as it happens."""
    return _watch(monkeypatch)


def _counts(repo: ProjectRepository) -> dict[int, float]:
    ids = [record.image_id for record in repo.images.all()]
    with connection() as conn:
        rows = conn.execute(
            select(column_value.c.image_id, column_value.c.num).where(column_value.c.image_id.in_(ids))
        )
        return {image_id: num for image_id, num in rows}


def test_writes_through_a_copy_refresh_the_columns_once_at_the_end(
    repo: ProjectRepository, refreshed: list[list[int]]
) -> None:
    first, second, third = (record.image_id for record in repo.images.all())
    before = repo.for_task("near")
    with repo.columns_once():
        _save(before, first, 1)
        _save(repo.for_task("far"), first, 5)
        _save(repo.for_task("near"), second, 2)
        repo.mark_changed([third])
        assert refreshed == []
    assert refreshed == [[first, second, third]]
    assert _counts(repo) == {first: 1, second: 2, third: 0}


def test_a_videos_columns_wait_for_the_end_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One video changes by an event, which has no image; another by an object on one of its frames."""
    folder = tmp_path / f"Clips{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    repo.classes.add(["car"])
    annotation_tasks.add_task(repo, TaskCreate(key="moves", type="event", classes=["turn", "stop"]))
    paths = [str(repo.videos_dir / f"{name}.mp4") for name in "abc"]
    clips = [repo.videos.add(VideoRecord(0, path, Path(path).name, 1.0, 5.0, 5, 64, 48)) for path in paths]
    turned, driven, _still = clips
    repo.videos.register_frames(driven, target_fps=5.0)
    boxes, moves = repo.tasks.all()
    events = [
        {"video_id": turned, "task_id": moves.task_id, "kind": "event", "label": label, "frame": frame}
        for frame, label in enumerate(("turn", "turn", "stop"))
    ]
    with transaction() as conn:
        conn.execute(insert(timeline_item), events)
    for key, task in (("moves", moves.key), ("cars", boxes.key)):
        source = {"type": "count", "task": task}
        columns.create_column(repo, ColumnCreate.model_validate({"key": key, "name": key, "source": source}))
    columns.recompute_all(repo, keys=["moves", "cars"])

    def counts() -> list[tuple[float | None, float | None]]:
        found = stored.stored_values(repo.project_scope, "video", clips, ["moves", "cars"])
        return [(found[clip]["moves"].num, found[clip]["cars"].num) for clip in clips]

    assert counts() == [(3, 0), (0, 0), (0, 0)]
    calls = _watch(monkeypatch)
    with repo.columns_once():
        repo.for_task(moves).classes.delete("turn", delete_annotations=True)
        _save(repo.for_task(boxes), repo.videos.frame_image_id(driven, 2), 2)
        assert calls == []
    assert calls == [[turned], [driven]]  # a video is a batch of its own
    assert counts() == [(1, 0), (0, 2), (0, 0)]


def test_a_block_opened_on_a_copy_holds_for_the_original(
    repo: ProjectRepository, refreshed: list[list[int]]
) -> None:
    first, second, _ = (record.image_id for record in repo.images.all())
    near = repo.for_task("near")
    with near.columns_once():
        with repo.columns_once():  # one inside another ends with the outer one
            _save(near, first, 1)
        assert refreshed == []
        repo.mark_changed([second])
    assert refreshed == [[first, second]]
    _save(near, first, 3)
    assert refreshed[1:] == [[first]]


def test_what_waited_in_a_failed_block_is_forgotten(
    repo: ProjectRepository, refreshed: list[list[int]]
) -> None:
    first, second, _ = (record.image_id for record in repo.images.all())
    near = repo.for_task("near")
    with pytest.raises(RuntimeError), repo.columns_once():
        near.mark_changed([first])
        raise RuntimeError("stop")
    assert refreshed == []
    near.mark_changed([second])
    assert refreshed == [[second]]


def test_a_copy_sees_its_task_alone(repo: ProjectRepository) -> None:
    first = repo.images.all()[0].image_id
    near, far = repo.for_task("near"), repo.for_task("far")
    _save(near, first, 1)
    _save(far, first, 2)

    def seen(by: ProjectRepository) -> int:
        with connection() as conn:
            scope = by.project_scope
            return len(
                conn.execute(select(annotation.c.id).where(scope.owned(), scope.in_scope(annotation))).all()
            )

    assert (seen(near), seen(far), seen(repo)) == (1, 2, 3)
    assert repo.bound_task is None and near.bound_task == repo.tasks.named("near")
    repo.tasks.archive("far")
    assert (seen(far), seen(repo)) == (2, 1)
