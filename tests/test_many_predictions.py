"""Predictions for many images take as many statements as those for one, and none that reads every run's."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from conftest import ensure_organisation
from sqlalchemy import Connection, event

from visiofirm.db.engine import connection, get_engine, is_sqlite
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import NotFound
from visiofirm.schemas.batch import AnnotationBatch
from visiofirm.services import runs
from visiofirm.services.annotating import proposals
from visiofirm.services.annotating.batch import save_batch


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    folder = tmp_path / f"Many{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    made.classes.add(["car"])
    made.images.add([(str(made.images.path(f"i{n:03}.png")), 64, 48) for n in range(60)])
    return made


@contextmanager
def _asked() -> Iterator[list[tuple[str, object]]]:
    asked: list[tuple[str, object]] = []

    def note(_conn: Connection, _cursor: object, statement: str, parameters: object, *_rest: object) -> None:
        asked.append((statement, parameters))

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        yield asked
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)


def _store(repo: ProjectRepository, run_id: str, count: int) -> None:
    found = [Annotation("car", AnnotationKind.RECT, box=BBox(1, 2, 9, 9), confidence=0.5)]
    ids = [record.image_id for record in repo.images.all()[:count]]
    proposals.store_predictions(repo, dict.fromkeys(ids, found), origin="model:m", run_id=run_id)


def _send(repo: ProjectRepository, _run_id: str, count: int) -> None:
    names = [Path(record.path).name for record in repo.images.all()[:count]]
    item = {"label": "car", "bbox": [1, 2, 9, 9], "confidence": 0.5}
    body = AnnotationBatch.model_validate({"predictions": {name: [item] for name in names}})
    assert save_batch(repo, body).predictions == count


@pytest.mark.parametrize("write", [_store, _send])
def test_many_images_take_as_many_statements_as_one(
    repo: ProjectRepository, write: Callable[[ProjectRepository, str, int], None]
) -> None:
    run_id = runs.create_run(repo, kind="detect", model="m").id
    taken = []
    for count in (1, 60):
        write(repo, run_id, 60)
        with _asked() as asked:
            write(repo, run_id, count)
        # The events of a batch are one an image, and each asks for the organisation.
        taken.append(sum(not s.startswith("SELECT project.org_id") for s, _ in asked))
    assert taken[0] == taken[1]


def test_replacing_predictions_does_not_read_all_there_are(repo: ProjectRepository) -> None:
    run_id = runs.create_run(repo, kind="detect", model="m").id
    _store(repo, run_id, 60)
    with _asked() as asked:
        _store(repo, run_id, 20)
    [(statement, parameters)] = [a for a in asked if a[0].startswith("DELETE FROM run_prediction")]
    with connection() as conn:
        if is_sqlite(conn):  # PostgreSQL reads a table this small whole, whatever is asked
            plan = [row[3] for row in conn.exec_driver_sql(f"EXPLAIN QUERY PLAN {statement}", parameters)]
            assert not [step for step in plan if step.startswith("SCAN run_prediction")], plan


def test_a_batch_names_the_image_that_is_not_there(repo: ProjectRepository) -> None:
    body = AnnotationBatch.model_validate({"annotations": {"i000.png": [], "gone.png": []}})
    with pytest.raises(NotFound) as refused:
        save_batch(repo, body)
    assert refused.value.context["image"] == "gone.png"
