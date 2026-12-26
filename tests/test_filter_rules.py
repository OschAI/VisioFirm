"""A person's filter becomes rules that the database layer compiles: what is refused, and what the rules find."""

from __future__ import annotations

import uuid
from base64 import urlsafe_b64encode
from collections.abc import Callable
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from sqlalchemy import update

from visiofirm import events
from visiofirm.db.engine import transaction
from visiofirm.db.filters.comparisons import Compare
from visiofirm.db.filters.images import IsImage, SimilarImages
from visiofirm.db.filters.objects import HasClass
from visiofirm.db.filters.sorting import cursor_of, order_of
from visiofirm.db.filters.tree import Rule, RuleGroup, opposite
from visiofirm.db.records import ImageFilter
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.plugins import registry
from visiofirm.services import similarity
from visiofirm.services.filter_rules import image_rules
from visiofirm.services.filters import parse_filter_data
from visiofirm.services.media import placing


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    """Four images, the first two with one and two cars."""
    folder = tmp_path / f"Rules{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    made.classes.add(["car"])
    made.images.add([(str(made.images.path(f"i{n}.png")), 64, 48) for n in range(4)])
    for count, record in enumerate(made.images.all()[:2], start=1):
        boxes = [BBox(4.0 * i, 0.0, 3.0, 3.0) for i in range(count)]
        cars = [Annotation(kind=AnnotationKind.RECT, label="car", box=box) for box in boxes]
        made.annotations.replace(record.image_id, cars, user_id=None)
    return made


def _found(repo: ProjectRepository, rule: Rule) -> list[int]:
    """The positions, from 0, of the images the rule lets through."""
    ids = [record.image_id for record in repo.images.all()]
    return [ids.index(image_id) for image_id in repo.browser.ids(ImageFilter(rules=rule))]


# ------------------------------------------------------------------- the rules
@pytest.mark.parametrize("key", ["colour", "col_cars", "Class"])
def test_a_rule_of_an_unknown_kind_is_refused_wherever_it_is(repo: ProjectRepository, key: str) -> None:
    rule = {"key": key, "value": "x"}
    for tree in (rule, {"or": [{"key": "class", "value": "car"}, {"not": [rule]}]}):
        with pytest.raises(ValidationFailed, match="Unknown filter key") as refused:
            image_rules(repo, parse_filter_data(tree))
        assert refused.value.context == {"key": key}


def test_rules_combine_and_a_group_without_rules_asks_nothing(repo: ProjectRepository) -> None:
    cars = HasClass(("car",))
    nothing = RuleGroup("or", ())
    assert _found(repo, cars) == [0, 1]
    assert _found(repo, opposite(cars)) == [2, 3]
    assert _found(repo, opposite(opposite(cars))) == [0, 1]
    assert _found(repo, nothing) == _found(repo, opposite(nothing)) == [0, 1, 2, 3]
    assert _found(repo, RuleGroup("or", (nothing, cars))) == [0, 1]


# ------------------------------------------------------------------ similarity
def test_a_search_by_likeness_may_find_thousands_or_none(repo: ProjectRepository) -> None:
    ids = [record.image_id for record in repo.images.all()]
    elsewhere = tuple(range(ids[-1] + 1, ids[-1] + 40_000))
    many = SimilarImages(tuple((image_id, 0.5) for image_id in (ids[2], *elsewhere, ids[0])))
    assert _found(repo, many) == [0, 2]
    assert _found(repo, opposite(many)) == [1, 3]
    assert _found(repo, RuleGroup("and", (many, HasClass(("car",))))) == [0]
    none = SimilarImages(())
    assert _found(repo, none) == []
    assert _found(repo, opposite(none)) == [0, 1, 2, 3]


def test_similar_images_come_best_first_and_no_more_than_asked(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = [record.image_id for record in repo.images.all()]
    meta = [(image_id, repo.project_id, f"i{n}.png") for n, image_id in enumerate(ids)]
    vectors = np.array([[1.0, 0.0], [0.2, 0.0], [0.9, 0.0], [-0.5, 0.0]], dtype=np.float32)
    monkeypatch.setattr(similarity, "load_vectors", lambda projects: (meta, vectors))

    def like_the_first(**asked: float) -> Rule:
        return image_rules(repo, parse_filter_data({"key": "similarity", "image": "i0.png", **asked}))

    third, second, last = (ids[2], 0.9), (ids[1], 0.2), (ids[3], -0.5)
    assert like_the_first() == SimilarImages((third, second))
    assert like_the_first(limit=1) == SimilarImages((third,))
    assert like_the_first(min_score=-1) == SimilarImages((third, second, last))
    assert like_the_first(min_score=0.95) == SimilarImages(())


def test_a_similarity_rule_lists_the_best_match_first(repo: ProjectRepository) -> None:
    ids = [record.image_id for record in repo.images.all()]
    alike = SimilarImages(((ids[3], 0.9), (ids[0], 0.3), (ids[1], 0.3)))
    more = SimilarImages(((ids[2], 0.8),))

    def listed(rules: Rule, order: str | None = None) -> list[int]:
        """What is listed; pages of one, and each image's place, must say the same."""
        f = ImageFilter(rules=rules)
        rows = repo.browser.page(f, order=order)
        names = [Path(row.path).name for row in rows]
        assert [repo.browser.position(f, order, name) for name in names] == list(range(len(names)))
        for row, following in pairwise(rows):
            after = repo.browser.page(f, order=order, after=cursor_of(row, order_of(f, order)), limit=1)
            assert [each.image_id for each in after] == [following.image_id]
        return [ids.index(row.image_id) for row in rows]

    # Two that are equally alike are in the order of their ids.
    assert listed(alike) == listed(RuleGroup("and", (RuleGroup("and", (alike,)),))) == [3, 0, 1]
    assert listed(alike, "similarity") == [0, 1, 3]
    assert listed(alike, "id") == [0, 1, 3]
    assert listed(alike, "-name") == [3, 1, 0]
    # What another rule let through has no score, and comes last.
    assert listed(RuleGroup("or", (alike, IsImage(Compare("eq", ids[2]))))) == [3, 0, 1, 2]
    assert listed(SimilarImages(())) == []
    # Several rules, or one that is denied, say no one order.
    for unclear, expected in ((RuleGroup("or", (more, alike)), [0, 1, 2, 3]), (opposite(alike), [2])):
        assert listed(unclear) == expected
        with pytest.raises(ValidationFailed, match="one similarity rule"):
            repo.browser.page(ImageFilter(rules=unclear), order="-similarity")


def test_a_page_goes_on_after_the_best_matches_were_deleted(repo: ProjectRepository) -> None:
    ids = [record.image_id for record in repo.images.all()]
    before = ImageFilter(rules=SimilarImages(((ids[3], 0.9), (ids[0], 0.8), (ids[1], 0.7), (ids[2], 0.6))))
    ended = cursor_of(repo.browser.page(before, limit=2)[-1], "-similarity")
    left = ImageFilter(rules=SimilarImages(((ids[1], 0.7), (ids[2], 0.6))))
    assert [row.image_id for row in repo.browser.page(left, after=ended)] == [ids[1], ids[2]]


# --------------------------------------------------------------------- cursors
def test_a_cursor_of_the_version_before_still_works(repo: ProjectRepository) -> None:
    """They are in the addresses people keep. Each was made by 2.0.0-beta, its image id aside."""
    first, second, *_ = (record.image_id for record in repo.images.all())
    moment = datetime(2026, 1, 5, 9, 30, tzinfo=UTC)
    with transaction() as conn:
        conn.execute(update(image).where(image.c.project_id == repo.project_id).values(updated_at=None))
        conn.execute(update(image).where(image.c.id == first).values(updated_at=moment))

    def pages(order: str) -> list[str]:
        rows = repo.browser.page(ImageFilter(), order=order)
        for position, row in enumerate(rows):
            after = repo.browser.page(ImageFilter(), order=order, after=cursor_of(row, order))
            assert [r.image_id for r in after] == [r.image_id for r in rows[position + 1 :]]
        return [cursor_of(row, order) for row in rows]

    assert pages("-objects")[0] == _written("2", second)
    assert pages("updated")[0] == _written('"2026-01-05T09:30:00+00:00"', first)
    assert pages("confidence")[0] == _written("null", first)
    assert pages("-id")[-1] == str(first)
    assert pages("name")[0] == "i0.png"


def _written(value: str, image_id: int) -> str:
    return urlsafe_b64encode(f'{{"v":{value},"id":{image_id}}}'.encode()).decode()


# --------------------------------------------------------------- adding images
def test_adding_images_stores_each_once_its_name_is_taken_then_tells(
    repo: ProjectRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps: list[tuple[str, int]] = []

    def step(name: str) -> Callable[..., None]:
        return lambda *_, **__: steps.append((name, len(repo.images.all())))

    monkeypatch.setattr(registry, "storage", object())
    monkeypatch.setattr(placing, "stored", step("stored"))
    monkeypatch.setattr(events, "emit", step("told"))
    new = [(repo.images.path(f"n{n}.png"), 8, 8) for n in range(2)]
    with placing.placing(repo) as placed:
        assert placing.add_images(repo, placed, new) == []
    assert steps == [("stored", 5), ("stored", 6), ("told", 6)]

    with placing.placing(repo) as placed:
        assert placing.add_images(repo, placed, new) == ["n0.png", "n1.png"]
        assert placing.add_images(repo, placed, []) == []
    assert len(steps) == 3, "what the project has is neither stored again nor told"
