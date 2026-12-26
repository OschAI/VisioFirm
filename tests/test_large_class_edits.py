"""A change of a class that many images have: the columns follow after it, and nobody waits for them."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

import pytest
from conftest import ensure_organisation
from fastapi.testclient import TestClient
from sqlalchemy import event, select

import visiofirm
from visiofirm.config import get_settings
from visiofirm.core.fields import AttributeDef, load_values
from visiofirm.db.columns import stale
from visiofirm.db.columns.stored import stored_values
from visiofirm.db.engine import atomic, connection, get_engine, rehearse
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.schemas.classes import ClassSchemaIn
from visiofirm.schemas.labels import ColumnCreate
from visiofirm.services import class_schema, columns
from visiofirm.services.annotating import class_changes

IMAGES = stale.MANY + 50


@pytest.fixture
def repo() -> ProjectRepository:
    """A car and a van on every image, each car with a number of its own, and columns that count the cars
    and add up their numbers."""
    folder = get_settings().projects_dir / f"Large{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    made.classes.add(["car", "van"])
    made.classes.set_schema("car", attributes=[AttributeDef(key="seats", type="number")], skeleton=None)
    made.images.add([(str(made.images_dir / f"i{n:03}.png"), 64, 48) for n in range(IMAGES)])
    box = BBox(0, 0, 4, 4)
    with atomic():
        for record in made.images.all():
            car = Annotation("car", AnnotationKind.RECT, box=box, attributes=f'{{"seats":{record.image_id}}}')
            van = Annotation("van", AnnotationKind.RECT, box=box)
            made.annotations.replace(record.image_id, [car, van], user_id=None, mark_reviewed=False)
    task = made.tasks.current().key
    for key, source in (
        ("cars", {"type": "count", "task": task, "cls": "car"}),
        ("seats", {"type": "aggregate", "task": task, "op": "sum", "field": "seats"}),
    ):
        columns.create_column(made, ColumnCreate(key=key, name=key, source=source))
    columns.recompute_all(made)
    return made


def _shown(repo: ProjectRepository, key: str) -> set[float | None]:
    found = stored_values(repo.project_scope, "image", [r.image_id for r in repo.images.all()], [key])
    return {values[key].num for values in found.values()}


@contextmanager
def _asked() -> Iterator[list[str]]:
    """The statements of the block, ``executemany`` ones once."""
    asked: list[str] = []

    def note(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        asked.append(statement)

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        yield asked
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)


def test_columns_follow_a_large_change_after_its_commit(repo: ProjectRepository) -> None:
    seen: list[set[float | None]] = []

    def later(scope: object) -> None:
        with connection() as conn:
            assert not conn.in_nested_transaction()
        seen.append(_shown(repo, "cars"))

    with stale.refreshed_by(later):
        assert repo.classes.rename("car", "auto") == IMAGES
    assert seen == [{1.0}]  # as it was before
    assert stale.token(repo.project_scope) is not None  # what a server finds
    columns.recompute_all(repo)
    assert _shown(repo, "cars") == {0.0}
    assert stale.token(repo.project_scope) is None


def test_without_a_server_the_columns_are_right_when_the_call_returns(repo: ProjectRepository) -> None:
    class_changes.merge_classes(repo, ["van"], "car")
    assert _shown(repo, "cars") == {2.0}
    class_schema.set_class_schema(repo, "car", ClassSchemaIn(attributes=[]))
    assert _shown(repo, "seats") == {None}
    class_changes.delete_class(repo, "car", delete_annotations=True)
    assert _shown(repo, "cars") == {0.0}
    assert stale.token(repo.project_scope) is None


def test_a_change_taken_back_leaves_nothing_to_refresh(repo: ProjectRepository) -> None:
    rehearse(lambda: repo.classes.rename("car", "auto"))
    assert stale.token(repo.project_scope) is None
    assert _shown(repo, "cars") == {1.0}


def test_a_second_change_during_the_refresh_is_not_forgotten(repo: ProjectRepository) -> None:
    with stale.refreshed_by(lambda scope: None):
        repo.classes.rename("car", "auto")
        first = stale.token(repo.project_scope)
        repo.classes.rename("auto", "car")
    assert first is not None
    stale.settle(repo.project_scope, first)
    assert stale.token(repo.project_scope) not in (None, first)
    columns.recompute_all(repo)
    assert stale.token(repo.project_scope) is None


def test_a_server_that_starts_refreshes_what_was_left(repo: ProjectRepository, monkeypatch) -> None:
    with stale.refreshed_by(lambda scope: None):
        repo.classes.rename("car", "auto")
    monkeypatch.setattr(stale, "PAUSE", timedelta(0))

    with TestClient(visiofirm.create_app()):
        for _ in range(100):
            if stale.token(repo.project_scope) is None:
                break
            time.sleep(0.1)
        assert _shown(repo, "cars") == {0.0}
    assert stale.token(repo.project_scope) is None


def test_values_of_their_own_are_stored_in_a_few_statements(repo: ProjectRepository) -> None:
    """One attribute goes and the other, different on each object, stays: no statement per object."""
    defs = [AttributeDef(key="seats", type="number"), AttributeDef(key="colour", type="text")]
    repo.classes.set_schema("car", attributes=defs, skeleton=None)
    for record in repo.images.all()[:3]:
        values = f'{{"colour":"red","seats":{record.image_id}}}'
        car = Annotation("car", AnnotationKind.RECT, box=BBox(0, 0, 4, 4), attributes=values)
        repo.annotations.replace(record.image_id, [car], user_id=None, mark_reviewed=False)
    with _asked() as asked:
        class_schema.set_class_schema(repo, "car", ClassSchemaIn(attributes=defs[:1]))
    assert sum(statement.startswith("UPDATE annotation SET attributes") for statement in asked) == 1
    with connection() as conn:
        stored = conn.execute(
            select(annotation.c.image_id, annotation.c.attributes).where(
                annotation.c.image_id.in_([r.image_id for r in repo.images.all()]),
                annotation.c.label == "car",
            )
        ).all()
    assert {image_id: load_values(values) for image_id, values in stored} == {
        record.image_id: {"seats": record.image_id} for record in repo.images.all()
    }


def test_the_images_are_not_locked_for_a_key_alone(repo: ProjectRepository) -> None:
    current = [AttributeDef(key="seats", type="number")]
    with _asked() as asked:
        class_schema.set_class_schema(repo, "car", ClassSchemaIn(hotkey="c", attributes=current))
        for_key = [s for s in asked if "FROM image" in s and "FOR NO KEY UPDATE" in s]
        class_schema.set_class_schema(repo, "car", ClassSchemaIn(attributes=[]))
    assert for_key == []
    if get_engine().dialect.name == "postgresql":
        assert [s for s in asked if "FROM image" in s and "FOR NO KEY UPDATE" in s]
