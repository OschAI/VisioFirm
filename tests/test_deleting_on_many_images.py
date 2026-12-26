"""Deleting what was drawn on more than one image asks for review, on every way there is."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from tests import test_rights_by_extent as extent
from tests.test_rights_by_extent import ALONG, NAMES, Site, _delete_set
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType

site = extent.site  # the fixture


@pytest.fixture
def drawn(site) -> ProjectRepository:
    """A project of two images, each with a box that a person drew."""
    repo = site.project(SetupType.BOUNDING_BOX)
    box = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 9, 9))
    for found in repo.images.all():
        repo.annotations.replace(found.image_id, [box], user_id=None)
    return repo


def _on(repo: ProjectRepository, names: list[str]) -> AnnotationScope:
    return AnnotationScope(image_ids=[repo.images.named(name).image_id for name in names])


def _drawn(repo: ProjectRepository) -> int:
    return len(repo.annotations.matching(kind="annotations"))


CLEAR: dict[str, Callable[[Site, str, ProjectRepository, list[str]], httpx.Response]] = {
    **{way: ask for way, ask in ALONG.items() if way not in ("a batch of no suggestions", "by id")},
    "by id": lambda site, who, repo, names: _delete_set(
        site, who, repo, annotation_ids=[a.annotation_id for a in repo.annotations.matching(_on(repo, names))]
    ),
    "annotations alone": lambda site, who, repo, names: _delete_set(
        site, who, repo, images=names, kind="annotations"
    ),
    "the tool that saves": lambda site, who, repo, names: site.tool(
        who, "save_annotations", project=repo.folder, annotations=dict.fromkeys(names, []), confirm=True
    ),
}


@pytest.mark.parametrize("way", CLEAR)
def test_deleting_what_was_drawn_on_several_images_asks_for_review(site, drawn, way):
    refused = CLEAR[way](site, "annotating", drawn, list(NAMES))
    assert refused.status_code == 403, refused.text
    assert "delete the annotations on 2 images" in refused.text and "reviewer" in refused.text
    assert _drawn(drawn) == 2
    assert CLEAR[way](site, "annotating", drawn, [NAMES[0]]).status_code == 200
    assert _drawn(drawn) == 1


@pytest.mark.parametrize("way", CLEAR)
def test_a_reviewer_deletes_what_was_drawn_on_several_images(site, drawn, way):
    done = CLEAR[way](site, "reviewing", drawn, list(NAMES))
    assert done.status_code == 200, done.text
    assert not _drawn(drawn)


@pytest.mark.parametrize("query", [{}, {"predictions": "false"}, {"mine_only": "true"}, {"dry_run": "true"}])
def test_clearing_a_project_asks_for_review(site, drawn, query):
    if "mine_only" in query:
        for found in drawn.images.all():
            drawn.annotations.replace(
                found.image_id, drawn.annotations.of_image(found.image_id), user_id=site.owner
            )
    path = f"/projects/{drawn.folder}/annotations"
    assert site.ask("annotating", "DELETE", path, **query).status_code == 403
    assert _drawn(drawn) == 2
    assert site.ask("annotating", "DELETE", path, image=NAMES[0], **query).status_code == 200
    assert site.ask("reviewing", "DELETE", path, **query).status_code == 200
