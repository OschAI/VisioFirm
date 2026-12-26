"""Whose data a project's queries give, each case noticed here when its condition is taken out."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from conftest import ensure_organisation
from sqlalchemy import delete, select

from visiofirm.accounts.user import create_user, get_user_by_username
from visiofirm.config import get_settings
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.comments import NewComment
from visiofirm.db.engine import connection, transaction
from visiofirm.db.item_meta import has_item_data, store_meta
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image, image_embedding
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import NotFound
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.labels import TemplateCreate
from visiofirm.services import templates
from visiofirm.services.project_schema.impact import compute_impact
from visiofirm.services.project_schema.reading import read_schema


def _account() -> int:
    """Somebody new, with an organisation of their own."""
    name = f"guard{uuid.uuid4().hex[:8]}"
    ensure_organisation()
    create_user("Some", "Body", name, f"{name}@guards.local", "pw", "acme")
    found = get_user_by_username(name)
    assert found is not None
    get_organisation_store().personal_organisation(found.id, name)
    return found.id


def _project() -> tuple[ProjectRepository, int]:
    """A project with one image, and the image's id."""
    folder = get_settings().projects_dir / f"Data{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    made.classes.add(["car"])
    made.images.add([(str(made.images.path("i.png")), 64, 48)])
    return made, made.images.ids_named(["i.png"])["i.png"]


# -------------------------------------------------------------------- comments
def test_a_comment_is_only_found_in_its_own_project() -> None:
    (mine, image_id), (other, _) = _project(), _project()
    author = _account()
    with transaction() as conn:
        remark = NewComment(image_id, author, None, "ours", None, None, "comment", None)
        comment_id = mine.comments.add(conn, remark, naming=[])
    for ask in (other.comments.get, other.comments.shown):
        with pytest.raises(NotFound):
            ask(comment_id)
    assert mine.comments.get(comment_id).body == "ours"


# ------------------------------------------------------------------- templates
@pytest.fixture
def template() -> Iterator[tuple[str, int]]:
    """The key of a saved template, and who made it."""
    owner = _account()
    document = ProjectSchemaDocument.model_validate(
        {"media": "image", "tasks": [{"key": "boxes", "type": "box", "classes": ["secret"]}]}
    )
    body = TemplateCreate(name=f"Guard {uuid.uuid4().hex[:8]}", document=document)
    key = templates.create_template(body, user_id=owner).key
    yield key, owner
    templates.delete_template(key, user_id=owner)


def _sees(key: str, user_id: int) -> tuple[bool, bool]:
    """Whether it is listed, and whether it is given by its key."""
    listed = key in {one.key for one in templates.list_templates(user_id)}
    try:
        templates.get_template(key, user_id=user_id)
    except NotFound:
        return listed, False
    return listed, True


def test_a_template_is_for_those_who_share_an_organisation(template: tuple[str, int]) -> None:
    key, owner = template
    assert _sees(key, owner) == (True, True)
    assert _sees(key, _account()) == (False, False)


def test_a_token_for_some_projects_sees_no_saved_template(template: tuple[str, int]) -> None:
    key, owner = template
    with acting_as(Actor(user_id=owner, projects=frozenset({"Cars"}))):
        assert _sees(key, owner) == (False, False)


# ------------------------------------------------------------------ embeddings
def test_an_image_deleted_meanwhile_gets_no_vector() -> None:
    repo, image_id = _project()
    repo.images.add([(str(repo.images.path("gone.png")), 64, 48)])
    gone = repo.images.ids_named(["gone.png"])["gone.png"]
    with transaction() as conn:
        conn.execute(delete(image).where(image.c.id == gone))
    repo.embeddings.put({image_id: b"\0" * 8, gone: b"\0" * 8}, model="m")
    with connection() as conn:
        stored = conn.execute(select(image_embedding.c.image_id).where(image_embedding.c.image_id == gone))
        assert stored.first() is None
    assert repo.embeddings.image_ids() == {image_id}


# -------------------------------------------------------------- schema changes
def test_a_class_that_goes_counts_what_people_drew_in_their_own_sets() -> None:
    repo, image_id = _project()
    box = Annotation("car", AnnotationKind.RECT, box=BBox(1.0, 1.0, 8.0, 8.0))
    repo.sets.create(image_id, _account(), [box])
    now = read_schema(repo)
    without = now.model_copy(deep=True)
    without.tasks[0].classes.clear()
    [loss] = compute_impact(repo, now, without)
    assert (loss.kind, loss.affected) == ("class_removed", 1)


# -------------------------------------------------------------------- metadata
def test_metadata_alone_is_something_said_of_an_image() -> None:
    repo, image_id = _project()
    with transaction() as conn:
        assert not has_item_data(conn, repo.project_id)
        store_meta(conn, "image", image_id, {"camera": "left"})
        assert has_item_data(conn, repo.project_id)
