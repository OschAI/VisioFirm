"""A project just imported is quick on PostgreSQL before that has counted it: a query may not lean on the counts."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from conftest import ensure_organisation
from sqlalchemy import insert, text

from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.engine import atomic, connection, get_engine, transaction
from visiofirm.db.records import ImageFilter
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation
from visiofirm.domain import SetupType
from visiofirm.services.annotating import many, proposals
from visiofirm.services.class_balance import class_balance

TABLES = ("image", "annotation")


@pytest.fixture(autouse=True)
def _small_projects_are_counted(tmp_path: Path) -> Iterator[None]:
    """The tables are as PostgreSQL counted them before the large project: its own rounds are off."""
    ensure_organisation()
    if get_engine().dialect.name == "sqlite":
        pytest.skip("SQLite plans these well without having counted")
    for _ in range(20):
        _project(tmp_path, 6, 3)
    _on_each("ALTER TABLE {} SET (autovacuum_enabled = false)", "ANALYZE {}")
    yield
    _on_each("ALTER TABLE {} RESET (autovacuum_enabled)")
    with transaction() as conn:  # the next test counts the tables without them
        conn.exec_driver_sql("DELETE FROM project WHERE name LIKE 'Large%%'")


def _on_each(*statements: str) -> None:
    with transaction() as conn:
        for statement in statements:
            for table in TABLES:
                conn.exec_driver_sql(statement.format(table))


def _project(tmp_path: Path, images: int, labelled: int) -> ProjectRepository:
    name = f"Large{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        tmp_path / name, name=name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    repo.classes.add(["car"])
    repo.images.add([(repo.images.path(f"{n}.png"), 64, 48) for n in range(images)])
    task_id = repo.tasks.current().task_id
    box = {"task_id": task_id, "kind": "rect", "label": "car", "x": 1, "y": 1, "width": 5, "height": 5}
    rows = [
        {**box, "image_id": record.image_id, "confidence": confidence}
        for record in repo.images.all()[:labelled]
        for confidence in (None, 0.6)
    ]
    with transaction() as conn:
        conn.execute(insert(annotation), rows)
    return repo


ASKED: dict[str, Callable[[ProjectRepository], int]] = {
    "counts": lambda repo: repo.browser.counts().done,
    "class balance": lambda repo: class_balance(repo).labelled_images,
    "all objects": lambda repo: len(repo.annotations.by_image()),
    "statistics": lambda repo: repo.statistics.summary().annotated_images,
    "what a run is measured against": lambda repo: len(
        repo.evaluations.images(repo.tasks.current().task_id, "none")[0]
    ),
}
ORDERS = ("confidence", "-min_confidence", "uncertainty", "-objects", "comments")


@pytest.mark.parametrize("name", ASKED)
def test_what_a_dashboard_asks_does_not_wait_for_postgresql_to_count(tmp_path: Path, name: str) -> None:
    repo = _project(tmp_path, 12_000, 6_000)
    with atomic(), connection() as conn:
        conn.execute(text("SET LOCAL statement_timeout = '1s'"))
        assert ASKED[name](repo) == 6_000


@pytest.mark.parametrize("order", ORDERS)
def test_no_order_of_the_images_waits_for_it_either(tmp_path: Path, order: str) -> None:
    repo = _project(tmp_path, 12_000, 6_000)
    with atomic(), connection() as conn:
        conn.execute(text("SET LOCAL statement_timeout = '1s'"))
        page = repo.browser.page(ImageFilter(), order=order)
        assert len(page) == 100
        assert repo.browser.position(ImageFilter(), order, Path(page[-1].path).name) == 99


CHANGES: dict[str, Callable[[ProjectRepository], int]] = {
    "accept": lambda repo: proposals.accept(repo, AnnotationScope())["accepted"],
    "delete": lambda repo: many.delete_many(repo, AnnotationScope(), kind="annotations")["deleted"],
}


@pytest.mark.parametrize("name", CHANGES)
def test_nor_does_a_change_of_all_objects(tmp_path: Path, name: str) -> None:
    repo = _project(tmp_path, 12_000, 6_000)
    with atomic(), connection() as conn:
        conn.execute(text("SET LOCAL statement_timeout = '1s'"))
        assert CHANGES[name](repo) == 6_000
