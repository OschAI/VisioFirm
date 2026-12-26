"""The image browser's list: its orders, pages, positions and totals say the same thing."""

from __future__ import annotations

import uuid
from functools import reduce
from operator import add
from pathlib import Path

import pytest
from conftest import ensure_organisation
from sqlalchemy import insert

from visiofirm.db.engine import transaction
from visiofirm.db.filters.sorting import cursor_of
from visiofirm.db.records import ImageFilter, ImageOrder
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image_comment
from visiofirm.db.users import get_account_store
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType

# Per image: how many objects, the confidence of each prediction, open comments.
IMAGES: tuple[tuple[int, tuple[float, ...], int], ...] = (
    (2, (0.5, 0.9), 0),
    (0, (0.5,), 1),
    (0, (), 0),
    (1, (), 2),
    (0, (0.9, 0.1), 1),
    (2, (0.5, 0.9), 0),
)
ALL = [0, 1, 2, 3, 4, 5]


def _objects(label: str, confidences: tuple[float | None, ...]) -> list[Annotation]:
    return [
        Annotation(
            kind=AnnotationKind.RECT, label=label, box=BBox(4.0 * i, 0.0, 3.0, 3.0), confidence=confidence
        )
        for i, confidence in enumerate(confidences)
    ]


def _project(parent: Path) -> ProjectRepository:
    folder = parent / f"Browser{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    made.classes.add(["car"])
    return made


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> ProjectRepository:
    made = _project(tmp_path_factory.mktemp("browser"))
    author = get_account_store().users()[0].id
    made.images.add([(made.images.path(f"i{n}.png"), 64, 48) for n in range(len(IMAGES))])
    for record, (objects, confidences, comments) in zip(made.images.all(), IMAGES, strict=True):
        if objects:
            made.annotations.replace(record.image_id, _objects("car", (None,) * objects), user_id=None)
        if confidences:
            made.predictions.put({record.image_id: _objects("car", confidences)})
        with transaction() as conn:
            for _ in range(comments):
                conn.execute(
                    insert(image_comment).values(image_id=record.image_id, author_id=author, body="?")
                )
    made.images.set_reviewed([made.images.all()[2].image_id], user_id=None)
    return made


@pytest.mark.parametrize(
    ("order", "expected"),
    [
        ("min_confidence", [4, 0, 1, 5, 2, 3]),
        ("-min_confidence", [0, 1, 5, 4, 2, 3]),
        ("-confidence", [0, 4, 5, 1, 2, 3]),
        ("objects", [1, 2, 4, 3, 0, 5]),
        ("-objects", [0, 5, 3, 1, 2, 4]),
        ("comments", [0, 2, 5, 1, 4, 3]),
        ("-comments", [3, 1, 4, 0, 2, 5]),
        ("agreement", ALL),
        ("name", ALL),
        ("-id", ALL[::-1]),
    ],
)
def test_pages_and_positions_follow_the_order(
    repo: ProjectRepository, order: ImageOrder, expected: list[int]
) -> None:
    every = ImageFilter()
    rows = repo.browser.page(every, order=order)
    names = [Path(row.path).name for row in rows]
    assert names == [f"i{n}.png" for n in expected]
    assert [repo.browser.position(every, order, name) for name in names] == ALL
    for place, row in enumerate(rows):
        after = repo.browser.page(every, order=order, after=cursor_of(row, order), limit=2)
        assert [Path(r.path).name for r in after] == names[place + 1 : place + 3]


def test_the_totals_are_those_of_the_filters(repo: ProjectRepository) -> None:
    counts = repo.browser.counts()
    assert (counts.total, counts.done, counts.pre_annotated, counts.unannotated) == (6, 4, 2, 0)
    assert repo.browser.count(ImageFilter(status="done")) == counts.done
    assert repo.browser.count(ImageFilter(status="pre_annotated")) == counts.pre_annotated


def test_an_average_does_not_depend_on_the_order_its_rows_are_read_in(tmp_path: Path) -> None:
    """The two images have the same predictions, written the other way round: equally uncertain, so in id order.

    The last digit of a sum of floats follows that order. On PostgreSQL a page and a position may read in
    different ones, after updates above all, and then disagree on a place in the list.
    """
    confidences = (0.1, 0.2, 0.7)
    first_way, other_way = (
        reduce(add, [1 - abs(2 * c - 1) for c in cs]) for cs in (confidences, confidences[::-1])
    )
    assert first_way != other_way
    repo = _project(tmp_path)
    repo.images.add([(repo.images.path(name), 64, 48) for name in ("a.png", "b.png")])
    first, second = repo.images.all()
    repo.predictions.put({first.image_id: _objects("car", confidences)})
    repo.predictions.put({second.image_id: _objects("car", confidences[::-1])})
    orders: tuple[ImageOrder, ...] = ("uncertainty", "-uncertainty")
    for order in orders:
        rows = repo.browser.page(ImageFilter(), order=order)
        assert [row.image_id for row in rows] == [first.image_id, second.image_id]
        assert [repo.browser.position(ImageFilter(), order, name) for name in ("a.png", "b.png")] == [0, 1]
        after = repo.browser.page(ImageFilter(), order=order, after=cursor_of(rows[0], order))
        assert [row.image_id for row in after] == [second.image_id]
        for row in rows:
            assert isinstance(row.sort_value, float)
            assert row.sort_value == row.uncertainty == 0.4


def test_a_task_is_sorted_by_its_own_values(tmp_path: Path) -> None:
    """The other task says the opposite, and more of it."""
    repo = _project(tmp_path)
    repo.images.add([(repo.images.path(name), 64, 48) for name in ("a.png", "b.png")])
    first, second = (record.image_id for record in repo.images.all())
    boxes = repo.for_task(repo.tasks.current())
    others = repo.for_task(repo.tasks.add("others", repo.tasks.current().type_key, "Others"))
    others.classes.add(["car"])
    boxes.annotations.replace(second, _objects("car", (None,)), user_id=None)
    others.annotations.replace(first, _objects("car", (None, None)), user_id=None)
    for task, one, other in ((boxes, (0.6,), (0.8,)), (others, (0.99, 0.99), (0.01,))):
        for image_id, confidences in ((first, one), (second, other)):
            task.predictions.put({image_id: _objects("car", confidences)})

    def listed(task: ProjectRepository, order: ImageOrder) -> list[int]:
        ids = [row.image_id for row in task.browser.page(ImageFilter(), order=order)]
        places = [task.browser.position(ImageFilter(), order, name) for name in ("a.png", "b.png")]
        assert [ids[place] for place in places if place is not None] == [first, second]
        return ids

    assert listed(boxes, "-max_confidence") == listed(boxes, "-objects") == [second, first]
    assert listed(others, "-max_confidence") == listed(others, "-objects") == [first, second]


def test_rows_come_in_the_order_asked_for(repo: ProjectRepository) -> None:
    ids = [record.image_id for record in repo.images.all()]
    asked = [ids[4], ids[0], ids[5], ids[2]]
    assert [row.image_id for row in repo.browser.rows([*asked, 10**9])] == asked
