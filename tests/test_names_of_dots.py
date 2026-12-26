"""A name that is only dots is lost in an address. No new one is taken; a class that has one can be renamed."""

from __future__ import annotations

import inspect
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert

import visiofirm
from tests.webhooking import png
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.db.engine import transaction
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import project_class
from visiofirm.domain import SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.sdk import Client, Project
from visiofirm.services import project_removal
from visiofirm.services.annotating import class_changes
from visiofirm.services.versions import refs

PROJECT = "/api/v1/projects/Dots"
SAVE = f"{PROJECT}/images/a.png/annotations"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    init_db()
    with TestClient(visiofirm.create_app()) as found:
        create_user("Dots", "Owner", "dotsowner", "dots@owner.test", "pw-long-enough", "acme")
        found.post("/auth/login", data={"identifier": "dotsowner", "password": "pw-long-enough"})
        owner = get_user_by_username("dotsowner")
        assert owner is not None
        org = get_organisation_store().personal_organisation(owner.id, owner.username)
        repo = ProjectRepository.create(
            project_root("Dots"), name="Dots", setup_type=SetupType.BOUNDING_BOX, org_id=org.org_id
        )
        repo.classes.add(["car"])
        repo.images_dir.mkdir()
        (repo.images_dir / "a.png").write_bytes(png())
        repo.images.add([(str(repo.images_dir / "a.png"), 32, 32)])
        yield found


def _box(label: str) -> dict[str, object]:
    return {"label": label, "bbox": [1, 1, 9, 9]}


def _tool(client: TestClient, tool: str, /, **arguments: object) -> httpx.Response:
    said = client.post(
        f"/api/v1/agent/tools/{tool}", json={"arguments": {"project": "Dots", **arguments}}
    ).json()
    return httpx.Response(400 if said.get("isError") else 200, json=said)


def _in_the_document(client: TestClient, name: str) -> httpx.Response:
    document = client.get(f"{PROJECT}/schema").json()
    document["tasks"][0]["classes"].append({"name": name})
    return client.put(f"{PROJECT}/schema", json={"document": document})


WAYS = {
    "added": lambda c, name: c.post(f"{PROJECT}/classes", json={"classes": [name]}),
    "renamed to": lambda c, name: c.post(f"{PROJECT}/classes/car/rename", json={"new_name": name}),
    "merged into": lambda c, name: c.post(
        f"{PROJECT}/classes/merge", json={"sources": ["car"], "target": name}
    ),
    "in the schema": _in_the_document,
    "of a new task": lambda c, name: c.post(
        f"{PROJECT}/tasks", json={"key": "more", "type": "box", "classes": [name]}
    ),
    "of a new project": lambda c, name: c.post(
        "/api/v1/projects", json={"name": "DotsNew", "setup_type": "Bounding Box", "classes": [name]}
    ),
    "drawn": lambda c, name: c.put(SAVE, json={"annotations": [_box(name)]}),
    "drawn in a draft": lambda c, name: c.put(SAVE, json={"annotations": [_box(name)], "draft": True}),
    "suggested": lambda c, name: c.put(
        f"{PROJECT}/images/a.png/predictions", json={"predictions": [_box(name)]}
    ),
    "added by the assistant": lambda c, name: _tool(c, "add_classes", classes=[name]),
    "renamed by the assistant": lambda c, name: _tool(c, "rename_class", name="car", new_name=name),
    "proposed by the assistant": lambda c, name: _tool(
        c, "write_predictions", image="a.png", predictions=[_box(name)]
    ),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("name", [".", "..", " .. ", "...", "a/../b"])
def test_no_new_class_is_called_dots(client, way, name):
    answer = WAYS[way](client, name)
    assert answer.status_code in (400, 422), answer.text
    assert "only dots" in answer.text
    assert client.get(f"{PROJECT}/classes").json() == ["car"]
    assert not project_root("DotsNew").exists()


@pytest.mark.parametrize("way", WAYS)
def test_no_new_class_has_a_name_too_long_to_store(client, way):
    answer = WAYS[way](client, "e" * 256)
    assert answer.status_code in (400, 422), answer.text
    assert "255 characters" in answer.text and "incident" not in answer.json()
    assert "e" * 40 in answer.text or "classes.1.name" in answer.text, "it says which"
    assert client.get(f"{PROJECT}/classes").json() == ["car"]


def test_the_longest_name_is_a_class(client):
    longest = "é" * 255
    assert client.post(f"{PROJECT}/classes", json={"classes": [longest]}).status_code == 200
    assert client.put(SAVE, json={"annotations": [_box(longest)]}).status_code == 200
    merged = client.post(f"{PROJECT}/classes/merge", json={"sources": [longest], "target": "car"})
    assert merged.status_code == 200, merged.text
    client.put(SAVE, json={"annotations": []})


@pytest.mark.parametrize("name", ["v1.2", "a..b", ".hidden", "and/or"])
def test_dots_beside_letters_are_a_name(client, name):
    assert client.post(f"{PROJECT}/classes", json={"classes": [name]}).status_code == 200
    assert (
        client.post(f"{PROJECT}/classes/merge", json={"sources": [name], "target": "car"}).status_code == 200
    )


@pytest.mark.parametrize("name", [".", "..", "...", "a/.", "a/./b", "a/../b"])
def test_no_tag_and_no_branch_is_called_dots(name):
    with pytest.raises(ValidationFailed):
        refs.validate_name(name)


@pytest.mark.parametrize("path", ["/api/v1/projects", "/api/v1/orgs"])
def test_no_project_and_no_organisation_is_called_dots(client, path):
    body = {"name": "..", "setup_type": "Bounding Box", "classes": ["car"]}
    assert client.post(path, json=body if "projects" in path else {"name": ".."}).status_code in (400, 422)


def test_nobody_is_called_dots(client):
    form = {
        "first_name": "A",
        "last_name": "B",
        "username": "..",
        "email": "d@d.test",
        "password": "pw-long-enough",
    }
    answer = client.post("/auth/register", data=form, follow_redirects=False)
    assert "dots" in answer.headers["location"]
    assert get_user_by_username("..") is None


# ------------------------------------------------- one that was there before
def _store(repo: ProjectRepository, name: str) -> None:
    if name in repo.classes.names():
        return
    row = {
        "project_id": repo.project_id,
        "task_id": repo.tasks.current().task_id,
        "name": name,
        "position": 5,
    }
    with transaction() as conn:
        conn.execute(insert(project_class).values(**row))


@pytest.fixture
def dotted(client) -> Iterator[ProjectRepository]:
    """The project with a class ``..``, as an earlier version took it."""
    repo = ProjectRepository.open(project_root("Dots"))
    _store(repo, "..")
    yield repo
    for name in set(repo.classes.names()) - {"car"}:
        repo.classes.delete(name, delete_annotations=True)


def test_a_stored_class_of_dots_stays_usable(client, dotted):
    assert client.put(SAVE, json={"annotations": [_box("..")]}).status_code == 200
    document = client.get(f"{PROJECT}/schema").json()
    assert client.put(f"{PROJECT}/schema", json={"document": document}).status_code == 200
    assert dotted.classes.names() == ["car", ".."]


def test_a_stored_class_of_dots_is_renamed_by_names_in_the_body(client, dotted):
    client.put(SAVE, json={"annotations": [_box("..")]})
    merged = client.post(f"{PROJECT}/classes/merge", json={"sources": [".."], "target": "tram"})
    assert merged.status_code == 200, merged.text
    assert dotted.classes.names() == ["car", "tram"]
    assert [a["label"] for a in client.get(SAVE).json()["annotations"]] == ["tram"]


# ------------------------------------------------- what no address can hold
@pytest.fixture
def deleted(monkeypatch) -> list[tuple[str, bool]]:
    """The classes that would have been deleted. Nothing is, and no project either: a name like these once took one along."""
    named: list[tuple[str, bool]] = []

    def record(
        _repo: ProjectRepository, name: str, *, delete_annotations: bool = False, dry_run: bool = False
    ) -> int:
        if not dry_run:
            named.append((name, delete_annotations))
        return 0

    def refuse(*_args: object, **_how: object) -> None:
        pytest.fail("a class was meant, and a project went")

    monkeypatch.setattr(class_changes, "delete_class", record)
    for name, member in vars(project_removal).items():
        if inspect.isfunction(member) and member.__module__ == project_removal.__name__:
            monkeypatch.setattr(project_removal, name, refuse)
    return named


@pytest.fixture
def project(client, monkeypatch) -> Project:
    """The project in the SDK, on the same server."""
    sdk = Client("http://testserver", retries=0)
    monkeypatch.setattr(sdk, "_http", client)
    return sdk.project("Dots")


ODD = ["..", ".", "and/or", "a/../b", "%2e%2e"]


@pytest.mark.parametrize("name", ODD)
def test_any_class_is_renamed_by_its_name_in_the_body(client, dotted, project, name):
    _store(dotted, name)
    client.put(SAVE, json={"annotations": [_box(name)]})
    assert project.rename_class(name, "tram", dry_run=True).changed == 1
    asked = client.post(f"{PROJECT}/classes/rename", json={"name": name, "new_name": "tram"})
    assert asked.status_code == 200, asked.text
    assert "tram" in dotted.classes.names() and name not in dotted.classes.names()
    assert [a["label"] for a in client.get(SAVE).json()["annotations"]] == ["tram"]


@pytest.mark.parametrize("name", ODD)
def test_any_class_is_deleted_by_its_name_in_the_body(client, dotted, project, deleted, name):
    _store(dotted, name)
    assert client.post(f"{PROJECT}/classes/delete", json={"name": name, "dry_run": True}).json()["dry_run"]
    assert deleted == []
    assert client.post(f"{PROJECT}/classes/delete", json={"name": name}).status_code == 200
    project.delete_class(name, delete_annotations=True)
    assert _tool(client, "delete_class", name=name, confirm=True).status_code == 200
    assert deleted == [(name, False), (name, True), (name, False)]


def test_the_assistant_renames_a_stored_class_of_dots(client, dotted):
    assert _tool(client, "rename_class", name="..", new_name="tram", confirm=True).status_code == 200
    assert dotted.classes.names() == ["car", "tram"]
