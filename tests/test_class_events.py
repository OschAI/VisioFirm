"""What a class change tells the audit trail and the webhooks, and what its dry run refuses, whoever asks."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from visiofirm import events
from visiofirm.db.repository import ProjectRepository
from visiofirm.projects import VFProjects
from visiofirm.sdk import Project
from visiofirm.services import class_policy
from visiofirm.services.annotating import class_changes
from visiofirm.services.class_policy import ClassLock

LIST = ["car", "bus", "van"]


@pytest.fixture(scope="module")
def http():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Class", "Teller", "classteller", "classteller@test.local", "pw", "tells")
    key = generate_api_key(get_user_by_username("classteller").id)
    with TestClient(visiofirm.create_app(), headers={"Authorization": f"Bearer {key}"}) as client:
        yield client


@pytest.fixture
def project(http, monkeypatch, request) -> Project:
    from visiofirm import Client

    name = f"Tell{abs(hash(request.node.name)) % 10**8}"
    body = {"name": name, "setup_type": "Bounding Box", "classes": LIST}
    assert http.post("/api/v1/projects", json=body).status_code == 201
    sdk = Client("http://testserver", retries=0)
    monkeypatch.setattr(sdk, "_http", http)
    return sdk.project(name)


@pytest.fixture
def told() -> Iterator[list[tuple[str, str | None, dict[str, object]]]]:
    heard: list[tuple[str, str | None, dict[str, object]]] = []

    def hear(event: events.Event) -> None:
        heard.append((event.action, event.target, event.details))

    events.subscribe("class.*", hear)
    yield heard
    events.unsubscribe(hear)


def _repo(project: Project) -> ProjectRepository:
    return VFProjects.require_project(project.name)


def _api(project: Project, act: str, **body: object) -> int:
    return project.client._http.post(f"/api/v1/projects/{project.name}/classes/{act}", json=body).status_code


def _tool(project: Project, tool: str, **arguments: object) -> bool:
    """Whether the tool did it, or said that it would."""
    sent = {"arguments": {"project": project.name, **arguments}}
    answer = project.client._http.post(f"/api/v1/agent/tools/{tool}", json=sent)
    return not answer.json()["isError"]


WAYS: dict[str, dict[str, Callable[[Project], object]]] = {
    "class.renamed": {
        "api": lambda p: _api(p, "rename", name="car", new_name=" auto "),
        "address": lambda p: _api(p, "car/rename", new_name="auto"),
        "sdk": lambda p: p.rename_class("car", "auto"),
        "tool": lambda p: _tool(p, "rename_class", name="car", new_name="auto", confirm=True),
        "service": lambda p: class_changes.rename_class(_repo(p), "car", "auto"),
    },
    "class.merged": {
        "api": lambda p: _api(p, "merge", sources=["car"], target="bus"),
        "sdk": lambda p: p.merge_classes(["car"], "bus"),
        "tool": lambda p: _tool(p, "merge_classes", sources=["car"], target="bus", confirm=True),
        "service": lambda p: class_changes.merge_classes(_repo(p), ["car"], "bus"),
    },
    "class.deleted": {
        "api": lambda p: _api(p, "delete", name="car"),
        "sdk": lambda p: p.delete_class("car"),
        "tool": lambda p: _tool(p, "delete_class", name="car", confirm=True),
        "service": lambda p: class_changes.delete_class(_repo(p), "car"),
    },
}
SAID = {
    "class.renamed": ("car", {"to": "auto", "changed": 0}),
    "class.merged": ("bus", {"sources": ["car"], "changed": 0}),
    "class.deleted": ("car", {"changed": 0}),
}


@pytest.mark.parametrize(("event", "way"), [(event, way) for event, ways in WAYS.items() for way in ways])
def test_a_change_is_told_once_whoever_makes_it(project, told, event, way) -> None:
    WAYS[event][way](project)
    assert "car" not in project.classes()
    assert told == [(event, *SAID[event])]


def test_what_changes_nothing_or_is_refused_is_not_told(project, told) -> None:
    assert _api(project, "merge", sources=["car"], target="car") == 200
    assert _api(project, "rename", name="car", new_name="bus") == 400
    for tool, arguments in (
        ("rename_class", {"name": "car", "new_name": "auto"}),
        ("merge_classes", {"sources": ["car"], "target": "bus"}),
        ("delete_class", {"name": "car"}),
    ):
        assert _tool(project, tool, **arguments)  # its dry run
    assert told == [] and project.classes() == LIST


REFUSED = {
    "rename to one there is": ("rename", {"name": "car", "new_name": "bus"}),
    "rename one there is not": ("rename", {"name": "tram", "new_name": "auto"}),
    "rename to a blank": ("rename", {"name": "car", "new_name": " "}),
    "merge one there is not": ("merge", {"sources": ["tram"], "target": "bus"}),
    "delete one there is not": ("delete", {"name": "tram"}),
    "delete one in use": ("delete", {"name": "van"}),
}


@pytest.mark.parametrize("what", REFUSED)
def test_a_dry_run_is_refused_as_the_change_is(project, what) -> None:
    from tests.test_class_lock import _box, _with_image

    repo, image = _with_image(project)
    repo.annotations.replace(image, [_box("van")], user_id=None)
    act, body = REFUSED[what]
    refused = _api(project, act, **body)
    assert refused >= 400
    assert _api(project, act, **body, dry_run=True) == refused
    assert not _tool(project, f"{act}_class{'es' if act == 'merge' else ''}", **body)


CHANGES = {
    "rename": {"name": "van", "new_name": "lorry"},
    "merge": {"sources": ["van"], "target": "bus"},
    "delete": {"name": "van", "delete_annotations": True},
}


@pytest.mark.parametrize("act", CHANGES)
def test_a_dry_run_meets_the_lock_and_changes_nothing(project, monkeypatch, act) -> None:
    from tests.test_class_lock import _box, _with_image

    repo, image = _with_image(project)
    repo.annotations.replace(image, [_box("van")], user_id=None)
    url = f"/api/v1/projects/{project.name}/classes/{act}"
    answer = project.client._http.post(url, json={**CHANGES[act], "dry_run": True}).json()
    assert answer == {"changed": 1, "dry_run": True, "classes": LIST}
    assert [a.label for a in repo.annotations.of_image(image)] == ["van"]
    monkeypatch.setattr(class_policy, "LOCKS", [lambda _repo, _who: ClassLock("Locked.")])
    for dry in (True, False):
        assert _api(project, act, **CHANGES[act], dry_run=dry) == 409
