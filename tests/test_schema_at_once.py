"""Two people changing the label schema of one project at once: neither loses the other's change unawares.

The second starts in the middle of the first's request, on a thread of its own.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator

import pytest
from conftest import ensure_organisation
from fastapi import Response
from fastapi.testclient import TestClient
from in_between import between, race, refusals, tried
from live_server import serving
from sqlalchemy import select

import visiofirm
from visiofirm.accounts.user import User, generate_api_key
from visiofirm.agent.tools import ToolContext
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.classes import get_attributes, set_attributes
from visiofirm.agent.tools.columns import add_column, delete_column, update_column
from visiofirm.agent.tools.schema import get_schema, set_schema
from visiofirm.api.v1 import columns as routes
from visiofirm.config import get_settings
from visiofirm.core.fields import AttributeDef
from visiofirm.db.columns.definitions import list_columns
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import project_schema
from visiofirm.db.users import get_account_store
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import Conflict, PreconditionFailed, Stale
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.classes import ClassSchemaIn
from visiofirm.schemas.labels import ColumnCreate, ColumnUpdate, SchemaUpdate
from visiofirm.sdk import Client, Project
from visiofirm.services.annotating import single
from visiofirm.services.class_schema import set_class_schema
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema

BATCH = {"type": "meta", "meta": "batch"}
READS_THE_VERSION = "SELECT project.schema_version FROM project"


@pytest.fixture
def repo() -> ProjectRepository:
    """A project with one class, car."""
    folder = get_settings().projects_dir / f"Atonce{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    made.classes.add(["car"])
    return made


@pytest.fixture
def client(user: User) -> Iterator[TestClient]:
    with TestClient(visiofirm.create_app()) as found:
        found.headers["Authorization"] = f"Bearer {generate_api_key(user.id)}"
        found.base_url = f"{found.base_url}/api/v1"
        yield found


@pytest.fixture
def user() -> User:
    ensure_organisation()
    [owner, *_others] = get_account_store().users()
    return User.of(owner)


def _versions(repo: ProjectRepository) -> list[tuple[int, str | None, list[str]]]:
    """Each stored version: its number, its note and the columns in it."""
    stored = select(project_schema).where(project_schema.c.project_id == repo.project_id)
    with connection() as conn:
        rows = conn.execute(stored.order_by(project_schema.c.version)).mappings().all()
    return [
        (row["version"], row["note"], [column["key"] for column in json.loads(row["document"])["columns"]])
        for row in rows
    ]


# --------------------------------------------------- a version for each change
class _Page:
    """The columns as the settings page changes them."""

    def __init__(self, repo: ProjectRepository, user: User) -> None:
        self.repo, self.user = repo, user

    def add(self, name: str) -> object:
        body = ColumnCreate.model_validate({"name": name, "source": BATCH})
        return routes.create_column(self.repo.folder, body, self.user, self.repo, None, Response())

    def rename(self, key: str, name: str) -> object:
        body = ColumnUpdate(name=name)
        return routes.update_column(self.repo.folder, key, body, self.user, self.repo, None, Response())

    def delete(self, key: str) -> object:
        return routes.delete_column(self.repo.folder, key, self.user, self.repo)


class _Assistant:
    """The same through the assistant's tools."""

    def __init__(self, repo: ProjectRepository, user: User) -> None:
        self.project, self.ctx = {"project": repo.folder}, ToolContext(user=user)

    def add(self, name: str) -> object:
        return add_column(self.ctx, Arguments(self.project | {"name": name, "source": BATCH}))

    def rename(self, key: str, name: str) -> object:
        return update_column(self.ctx, Arguments(self.project | {"key": key, "name": name}))

    def delete(self, key: str) -> object:
        return delete_column(self.ctx, Arguments(self.project | {"key": key, "confirm": True}))


@pytest.mark.parametrize("through", [_Page, _Assistant])
def test_two_changes_of_the_columns_at_once_each_get_a_version(
    repo: ProjectRepository, user: User, through: Callable[[ProjectRepository, User], _Page | _Assistant]
) -> None:
    person = through(repo, user)
    person.add("Old")
    start = read_schema(repo).version
    between(lambda: person.add("One"), READS_THE_VERSION, lambda: person.add("Two"))
    between(lambda: person.rename("old", "Older"), READS_THE_VERSION, lambda: person.delete("two"))
    between(lambda: person.delete("old"), READS_THE_VERSION, lambda: person.rename("one", "First"))
    assert _versions(repo)[-6:] == [
        (start + 1, "column added: one", ["old", "one"]),
        (start + 2, "column added: two", ["old", "one", "two"]),
        (start + 3, "column updated: old", ["old", "one", "two"]),
        (start + 4, "column deleted: two", ["old", "one"]),
        (start + 5, "column deleted: old", ["one"]),
        (start + 6, "column updated: one", ["one"]),
    ]
    assert [column.name for column in list_columns(repo.project_scope)] == ["First"]


# -------------------------------------------------------- the whole document
def _with_field(repo: ProjectRepository, key: str) -> SchemaUpdate:
    """The project's document as it is now, and one more field."""
    document = read_schema(repo)
    fields = [*document.fields, AttributeDef(key=key, type="text")]
    return SchemaUpdate(document=document.model_copy(update={"fields": fields}))


def test_a_class_added_while_a_document_is_stored_stays(repo: ProjectRepository) -> None:
    asked = _with_field(repo, "note")
    between(lambda: apply_schema(repo, asked), "FROM item_response", lambda: repo.classes.add(["bus"]))
    assert repo.classes.names() == ["car", "bus"]
    assert [field.key for field in read_schema(repo).fields] == ["note"]
    assert [note for _version, note, _columns in _versions(repo)][-1] == "classes added: bus"


def test_a_field_added_while_a_document_without_it_is_stored_is_told(repo: ProjectRepository) -> None:
    first, second = _with_field(repo, "note"), _with_field(repo, "site")
    _done, answer = between(
        lambda: apply_schema(repo, first), "FROM item_response", tried(lambda: apply_schema(repo, second))
    )
    assert isinstance(answer, Conflict)
    assert [(loss["kind"], loss["name"]) for loss in answer.context["impact"]] == [("field_removed", "note")]
    assert [field.key for field in read_schema(repo).fields] == ["note"]


def test_an_object_changed_while_values_are_mapped_keeps_its_change(repo: ProjectRepository) -> None:
    colour = AttributeDef(key="colour", type="choice", options=["red", "blue"])
    note = AttributeDef(key="note", type="text")
    repo.classes.set_schema("car", attributes=[colour, note], skeleton=None)
    repo.images.add([(str(repo.images.path("i.png")), 64, 48)])
    [image] = repo.images.all()
    drawn = Annotation(
        kind=AnnotationKind.RECT,
        label="car",
        box=BBox(1.0, 1.0, 5.0, 5.0),
        attributes=json.dumps({"colour": "red"}),
    )
    repo.annotations.replace(image.image_id, [drawn], user_id=None)
    [stored] = repo.annotations.rows(image.image_id)
    changes = {"attributes": {"note": "dented"}}
    document = read_schema(repo).model_copy(deep=True)
    document.tasks[0].classes[0].attributes[0].options.remove("red")
    between(
        lambda: apply_schema(repo, SchemaUpdate(document=document, confirm=True, strategy="map")),
        "SELECT annotation.id, annotation.task_id",
        tried(lambda: single.patch_annotation(repo, int(str(stored["id"])), changes)),
    )
    left = repo.annotations.get(int(str(stored["id"])))
    assert json.loads(left.attributes or "{}") == {"note": "dented"}


# ---------------------------------------------------------- what was read
def test_a_document_read_before_anothers_change_is_refused_with_its_tag(
    repo: ProjectRepository, client: TestClient
) -> None:
    path = f"/projects/{repo.folder}/schema"
    read = client.get(path)
    asked = {"document": read.json(), "confirm": True}
    column = {"name": "Batch", "source": BATCH}
    assert client.post(f"/projects/{repo.folder}/columns", json=column).status_code == 201

    refused = client.put(path, json=asked, headers={"If-Match": read.headers["ETag"]})
    now = client.get(path)
    assert (refused.status_code, refused.json()["error"]) == (412, "stale")
    assert refused.json()["context"]["current_etag"] == now.headers["ETag"]
    assert [column["key"] for column in now.json()["columns"]] == ["batch"]

    asked["document"] = now.json() | {"fields": [{"key": "note", "type": "text"}]}
    stored = client.put(path, json=asked, headers={"If-Match": now.headers["ETag"]})
    assert stored.status_code == 200
    assert stored.headers["ETag"] == client.get(path).headers["ETag"] != now.headers["ETag"]


class _Slow(Project):
    """A script during which something else happens, right after it read the schema for the first time."""

    meanwhile: Callable[[], object] | None = None

    def schema(self, version: int | None = None) -> ProjectSchemaDocument:
        read = super().schema(version)
        if self.meanwhile is not None:
            happens, self.meanwhile = self.meanwhile, None
            happens()
        return read


def test_a_field_added_meanwhile_outlives_a_scripts_change_of_another(
    repo: ProjectRepository, user: User
) -> None:
    with serving(visiofirm.create_app()) as url:
        project = _Slow(Client(url, api_key=generate_api_key(user.id)), repo.folder)
        project.meanwhile = lambda: apply_schema(repo, _with_field(repo, "site"))
        project.fields.add({"key": "note", "type": "text"})
        project.meanwhile = lambda: apply_schema(repo, _with_field(repo, "shift"))
        project.fields.remove("note", confirm=True)
    assert [field.key for field in read_schema(repo).fields] == ["site", "shift"]


def test_the_assistant_is_told_of_a_change_since_it_read_the_schema(
    repo: ProjectRepository, user: User
) -> None:
    ctx, args = ToolContext(user=user), Arguments({"project": repo.folder})
    read = get_schema(ctx, args).data["schema"]
    repo.classes.add(["bus"])
    with pytest.raises(PreconditionFailed):
        set_schema(
            ctx, Arguments(args | {"document": read, "confirm": True, "if_match": str(read["version"])})
        )
    assert repo.classes.names() == ["car", "bus"]


# ------------------------------------------------------- one class's attributes
COLOUR = {"key": "colour", "type": "text"}
SIZE = {"key": "size", "type": "text"}


def _attributes(repo: ProjectRepository) -> list[str]:
    return [defn.key for defn in repo.classes.schema("car").attributes]


def test_a_class_read_before_anothers_change_is_refused_with_its_tag(
    repo: ProjectRepository, client: TestClient
) -> None:
    path = f"/projects/{repo.folder}/classes/car/schema"
    read = client.get(path)
    theirs = client.put(path, json={"attributes": [SIZE]}, headers={"If-Match": read.headers["ETag"]})
    assert theirs.status_code == 200
    assert theirs.headers["ETag"] == client.get(path).headers["ETag"] != read.headers["ETag"]

    refused = client.put(path, json={"attributes": [COLOUR]}, headers={"If-Match": read.headers["ETag"]})
    assert (refused.status_code, refused.json()["error"]) == (412, "stale")
    assert refused.json()["context"]["current_etag"] == theirs.headers["ETag"]
    assert _attributes(repo) == ["size"]

    assert client.put(path, json={"attributes": [COLOUR]}).status_code == 200  # without a tag, the last wins
    assert _attributes(repo) == ["colour"]


def test_of_two_changes_of_a_class_with_one_tag_one_is_refused(repo: ProjectRepository) -> None:
    tag = str(read_schema(repo).version)

    def change(attribute: dict[str, str]) -> object:
        body = ClassSchemaIn.model_validate({"attributes": [attribute]})
        return set_class_schema(repo, "car", body, if_match=tag)

    [refused] = refusals(race(lambda: change(COLOUR), lambda: change(SIZE)))
    assert isinstance(refused, PreconditionFailed)
    assert len(_attributes(repo)) == 1


def test_a_script_and_the_assistant_send_the_version_they_read(repo: ProjectRepository, user: User) -> None:
    ctx, args = ToolContext(user=user), Arguments({"project": repo.folder})
    with serving(visiofirm.create_app()) as url:
        project = Project(Client(url, api_key=generate_api_key(user.id)), repo.folder)
        read = str(project.schema().version)
        assert get_attributes(ctx, args).data["version"] == int(read)
        project.class_schema("car", [SIZE], if_match=read)
        with pytest.raises(Stale):
            project.class_schema("car", [COLOUR], if_match=read)
    with pytest.raises(Stale):
        set_attributes(ctx, Arguments(args | {"class_name": "car", "attributes": [COLOUR], "if_match": read}))
    assert _attributes(repo) == ["size"]
