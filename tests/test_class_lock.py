"""A locked class list: nothing changes it, whatever the way, and a person can ask for the change.

The plugin here is the smallest there can be: one function that says "locked, and a request is possible".
"""

from __future__ import annotations

import json

import pytest
from PIL import Image
from sqlalchemy import insert

from visiofirm import Client
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.core.actor import Actor
from visiofirm.db import agent_journal as journal
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import agent_session
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.errors import AuthorizationFailed, ClassesLocked, Conflict, NotFound, ValidationFailed
from visiofirm.projects import VFProjects
from visiofirm.services import class_policy
from visiofirm.services.annotating import undoing
from visiofirm.services.class_policy import ClassEdit, ClassLock
from visiofirm.services.imports.project import import_annotations
from visiofirm.services.versions import branches, committing, merging

LIST = ["car", "bus", "van"]


class Governance:
    """What such a plugin keeps: the projects locked, and what was asked for."""

    def __init__(self) -> None:
        self.locked: set[str] = set()
        self.can_ask = True
        self.asked: list[ClassEdit] = []

    def lock(self, repo: ProjectRepository, who: Actor) -> ClassLock | None:
        if repo.folder not in self.locked:
            return None
        return ClassLock(
            "The class list is locked.",
            decided_by="the leads of the project",
            ask=self._store if self.can_ask else None,
        )

    def _store(self, edit: ClassEdit) -> int:
        self.asked.append(edit)
        return len(self.asked)


@pytest.fixture
def plugin(monkeypatch) -> Governance:
    held = Governance()
    monkeypatch.setattr(class_policy, "LOCKS", [held.lock])
    return held


@pytest.fixture(scope="module")
def http():
    from fastapi.testclient import TestClient

    import visiofirm

    init_db()
    create_user("Class", "Locker", "classlocker", "classlocker@test.local", "pw", "locks")
    key = generate_api_key(get_user_by_username("classlocker").id)
    with TestClient(visiofirm.create_app()) as client:
        client.headers["Authorization"] = f"Bearer {key}"
        client.key = key
        yield client


@pytest.fixture
def project(http, plugin, monkeypatch, request) -> object:
    """A project of three classes whose list is locked, through the SDK."""
    name = f"Lock{abs(hash(request.node.name)) % 10**8}"
    body = {"name": name, "setup_type": "Bounding Box", "classes": LIST}
    assert http.post("/api/v1/projects", json=body).status_code == 201
    plugin.locked.add(name)
    sdk = Client("http://testserver", api_key=http.key, retries=0)
    monkeypatch.setattr(sdk, "_http", http)
    return sdk.project(name)


def _repo(project) -> ProjectRepository:
    return VFProjects.require_project(project.name)


def _document(project, **changes) -> dict[str, object]:
    document = project.client.request("GET", f"/projects/{project.name}/schema")
    document["tasks"][0]["classes"] = [{"name": name} for name in changes["classes"]]
    return {"document": document, "confirm": True, "strategy": changes.get("strategy", "archive")}


def _put_schema(project, **changes) -> object:
    return project.client.request(
        "PUT", f"/projects/{project.name}/schema", json=_document(project, **changes)
    )


def _tool(project, tool: str, **arguments) -> object:
    arguments = {"project": project.name, "confirm": True, **arguments}
    answer = project.client.request("POST", f"/agent/tools/{tool}", json={"arguments": arguments})
    if answer["isError"]:  # which is how a tool is refused
        assert '"can_ask": true' in (told := answer["content"][0]["text"])
        raise ClassesLocked(told)
    return answer


def _task(project, method: str, path: str = "", **sent) -> object:
    return project.client.request(method, f"/projects/{project.name}/tasks{path}", **sent)


COLOUR = {"classes": {"car": {"stroke_color": "#ff0000"}}}
WAYS = {
    "add": lambda p: p.add_classes(["truck"]),
    "rename": lambda p: p.rename_class("car", "auto"),
    "merge": lambda p: p.merge_classes(["car"], "bus"),
    "delete": lambda p: p.delete_class("car"),
    "reorder": lambda p: p.reorder_classes(["bus", "car", "van"]),
    "colour in the settings": lambda p: p.client.request(
        "PATCH", f"/projects/{p.name}/settings", json={"annotation_style": COLOUR}
    ),
    "colour in the style": lambda p: p.client.request(
        "PUT", f"/projects/{p.name}/style", json={"style": COLOUR}
    ),
    "schema, a class more": lambda p: _put_schema(p, classes=[*LIST, "truck"]),
    "schema, a class less": lambda p: _put_schema(p, classes=["car", "bus"]),
    "schema, a class less with its work": lambda p: _put_schema(p, classes=["car"], strategy="map"),
    "schema, another name": lambda p: _put_schema(p, classes=["auto", "bus", "van"]),
    "schema, another order": lambda p: _put_schema(p, classes=["bus", "car", "van"]),
    "a task with classes": lambda p: _task(
        p, "POST", json={"key": "more", "type": "polygon", "classes": ["truck"]}
    ),
    "tool add": lambda p: _tool(p, "add_classes", classes=["truck"]),
    "tool rename": lambda p: _tool(p, "rename_class", name="car", new_name="auto"),
    "tool merge": lambda p: _tool(p, "merge_classes", sources=["car"], target="bus"),
    "tool delete": lambda p: _tool(p, "delete_class", name="car"),
    "tool reorder": lambda p: _tool(p, "reorder_classes", classes=["bus", "car", "van"]),
    "tool colour": lambda p: _tool(p, "set_class_style", **{"class": "car", "stroke_color": "#ff0000"}),
    "a script": lambda p: VFProjects.add_classes_to_project(p.name, ["truck"]),
}


@pytest.mark.parametrize("way", WAYS)
def test_no_way_passes_the_lock(project, plugin, way) -> None:
    def told() -> object:
        settings = project.client.request("GET", f"/projects/{project.name}/settings")
        return settings["classes"], settings["annotation_style"], _task(project, "GET")

    before = told()
    with pytest.raises(ClassesLocked) as refused:
        WAYS[way](project)
    assert told() == before
    assert refused.value.status_code == 409
    assert str(refused.value).startswith("The class list is locked. This would ")
    assert plugin.asked == []  # a refusal asks for nothing by itself


@pytest.mark.parametrize("way", WAYS)
def test_without_a_lock_each_way_changes_the_list(project, plugin, way) -> None:
    plugin.locked.clear()
    WAYS[way](project)


def test_a_task_does_not_take_its_classes_away_or_bring_them_back(project, plugin) -> None:
    plugin.locked.clear()
    _task(project, "POST", json={"key": "more", "type": "polygon", "classes": ["truck"]})
    _task(project, "POST", json={"key": "empty", "type": "obb"})
    repo = _repo(project)
    plugin.locked.add(project.name)
    with pytest.raises(ClassesLocked, match="delete the task more with its classes"):
        _task(project, "DELETE", "/more")
    with pytest.raises(ClassesLocked, match="archive the task more"):
        repo.tasks.archive("more")
    _task(project, "DELETE", "/empty")
    plugin.locked.clear()
    repo.tasks.archive("more")
    plugin.locked.add(project.name)
    with pytest.raises(ClassesLocked):
        _task(project, "PATCH", "/more", json={"archived": False})


def test_what_is_no_change_of_the_list_goes_on(project, plugin) -> None:
    """The classes there are, their attributes and keys, how thick they are drawn, and the rest of a schema."""
    assert project.add_classes(["car"]).added == 0
    assert project.reorder_classes(LIST) == LIST
    _put_schema(project, classes=LIST)
    plugin.locked.clear()
    old = {"car": {"stroke_color": "#f00"}, "gone": {"stroke_color": "#111111"}}
    project.client.request("PUT", f"/projects/{project.name}/style", json={"style": {"classes": old}})
    plugin.locked.add(project.name)
    width = {"annotation_style": {"classes": {"car": {"stroke_width": 4, "stroke_color": "#FF0000"}}}}
    project.client.request("PATCH", f"/projects/{project.name}/settings", json=width)
    project.class_schema("car", hotkey="shift+3")


def _with_image(project) -> tuple[ProjectRepository, int]:
    repo = _repo(project)
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    path = repo.images_dir / "a.png"
    Image.new("RGB", (64, 48)).save(path)
    repo.images.add([(str(path.resolve()), 64, 48)])
    return repo, repo.images.all()[0].image_id


def _box(label: str) -> Annotation:
    return Annotation(kind=AnnotationKind.RECT, label=label, box=BBox(4, 4, 20, 20))


@pytest.mark.parametrize("back", ["merge", "undo"])
def test_a_merge_or_an_undo_brings_no_class_back(project, plugin, back) -> None:
    plugin.locked.clear()
    repo, image = _with_image(project)
    if back == "merge":
        committing.commit(repo, "Before")
        branches.create_branch(repo, "work")
        branches.write_branch(repo, "work", image, [_box("van")])
        committing.commit(repo, "On the branch", branch="work")
        repo.classes.delete("van")
    else:
        repo.annotations.replace(image, [_box("van")], user_id=None)
        with transaction() as conn:
            conn.execute(insert(agent_session).values(id=repo.folder, user_id=1, channel="mcp"))
        held = {"image_id": image, "project_id": repo.project_id, "rows": repo.annotations.rows(image)}
        journal.append_entries(repo.folder, "journal", [held])
        repo.classes.delete("van", delete_annotations=True)
    act = (
        (lambda: merging.merge(repo, "work"))
        if back == "merge"
        else (lambda: undoing.undo_session(repo, repo.folder))
    )
    plugin.locked.add(project.name)
    with pytest.raises(ClassesLocked, match="This would add van") as refused:
        act()
    assert refused.value.changes == [{"action": "add", "task": "box", "classes": ["van"]}]
    assert repo.classes.names() == ["car", "bus"]
    assert repo.annotations.of_image(image) == []
    plugin.locked.clear()
    act()
    assert repo.classes.names() == LIST


def test_an_import_says_which_classes_are_not_in_the_list(project, plugin, tmp_path) -> None:
    repo, image = _with_image(project)
    names = ["car", "elephant", "zebra"]
    coco = {
        "images": [{"id": 1, "file_name": "a.png", "width": 64, "height": 48}],
        "categories": [{"id": n, "name": name} for n, name in enumerate(names)],
        "annotations": [
            {"id": n, "image_id": 1, "category_id": of, "bbox": [4, 4, 20, 20]}
            for n, of in enumerate([0, 1, 1, 2])
        ],
    }
    (tmp_path / "boxes.json").write_text(json.dumps(coco))
    told: list = []
    import_annotations(repo, tmp_path, rejected=told)
    assert repo.classes.names() == LIST
    assert [a.label for a in repo.annotations.of_image(image)] == ["car"]
    (note,) = [one for one in told if "locked" in one.reason]
    assert note.filename == "boxes.json"
    assert "elephant (2), zebra (1)" in note.reason
    assert "the leads of the project decide" in note.reason
    plugin.locked.clear()
    told.clear()
    import_annotations(repo, tmp_path, rejected=told)
    assert not [one for one in told if "locked" in one.reason]


CHANGES = [
    {"action": "add", "classes": ["truck"]},
    {"action": "rename", "from": "car", "to": "auto"},
    {"action": "merge", "sources": ["car"], "target": "bus"},
    {"action": "delete", "name": "car", "delete_annotations": True},
    {"action": "reorder", "classes": ["bus", "car", "van"]},
    {"action": "recolour", "name": "car", "stroke_color": "#ff0000", "fill_color": None},
]


@pytest.mark.parametrize("change", CHANGES, ids=lambda change: change["action"])
def test_each_change_can_be_asked_for(project, plugin, change) -> None:
    asked = project.request_class_change(change)
    assert (asked.id, asked.action, asked.decided_by) == (1, change["action"], "the leads of the project")
    (edit,) = plugin.asked
    assert {"action": edit.action, **edit.payload} == change
    assert edit.task == (None if change["action"] == "recolour" else "box")
    assert project.classes() == LIST


def test_a_refusal_has_what_to_ask_for(project, plugin) -> None:
    with pytest.raises(ClassesLocked, match="You can ask for it: the leads of the project decide") as refused:
        _put_schema(project, classes=["car", "bus", "truck"])
    assert [change["action"] for change in refused.value.changes] == ["delete", "add"]
    for change in refused.value.changes:
        project.request_class_change(change)
    assert [edit.action for edit in plugin.asked] == ["delete", "add"]
    answer = _tool(project, "request_class_change", change={"action": "add", "classes": ["tram"]})
    assert "the leads of the project" in json.dumps(answer) and len(plugin.asked) == 3


def test_what_cannot_be_asked_for(project, plugin) -> None:
    for change, error in [
        ({"action": "add", "classes": ["car"]}, ValidationFailed),
        ({"action": "rename", "from": "tram", "to": "auto"}, NotFound),
        ({"action": "rename", "from": "car", "to": "bus"}, ValidationFailed),
        ({"action": "merge", "sources": ["car"], "target": "car"}, ValidationFailed),
        ({"action": "reorder", "classes": ["car"]}, ValidationFailed),
        ({"action": "archive_task"}, ValidationFailed),
    ]:
        with pytest.raises(error):
            project.request_class_change(change)
    plugin.can_ask = False
    with pytest.raises(AuthorizationFailed, match="cannot be asked for"):
        project.request_class_change(CHANGES[0])
    with pytest.raises(ClassesLocked) as refused:
        project.add_classes(["truck"])
    assert "You can ask" not in str(refused.value) and refused.value.context["can_ask"] is False
    plugin.locked.clear()
    with pytest.raises(Conflict, match="not locked for you"):
        project.request_class_change(CHANGES[0])
    assert plugin.asked == []


def test_the_page_is_told_beforehand(http, project, plugin, monkeypatch) -> None:
    from visiofirm.plugins import Refused, registry

    def told(of: str = "class_lock") -> object:
        return project.client.request("GET", f"/projects/{project.name}/settings")[of]

    locked = {
        "reason": "The class list is locked.",
        "can_ask": True,
        "decided_by": "the leads of the project",
    }
    assert told() == told("class_add_lock") == locked
    plugin.can_ask = False
    assert told() == told("class_add_lock") == locked | {"can_ask": False}
    plugin.locked.clear()
    assert told() is told("class_add_lock") is None
    refusing = [lambda *asked: Refused("Not your role") if asked[3] == "admin" else None]
    monkeypatch.setattr(registry, "project_authorizers", refusing)
    assert told()["reason"] == "Not your role" and told()["can_ask"] is False


def test_who_may_annotate_may_add_a_class_but_not_change_one(http, project, plugin, monkeypatch) -> None:
    """The page took adding for a change of the list, and the server did not."""
    from visiofirm.plugins import Refused, registry

    def add_lock() -> object:
        return project.client.request("GET", f"/projects/{project.name}/settings")["class_add_lock"]

    refusing = [lambda *asked: Refused("Not your role") if asked[3] in ("admin", "settings") else None]
    monkeypatch.setattr(registry, "project_authorizers", refusing)
    assert add_lock()["reason"] == "The class list is locked.", "a plugin's lock holds for adding"
    with pytest.raises(ClassesLocked):
        project.add_classes(["tram"])
    project.request_class_change({"action": "add", "classes": ["tram"]})
    assert [edit.action for edit in plugin.asked] == ["add"]
    plugin.locked.clear()
    assert add_lock() is None
    project.add_classes(["tram"])
    with pytest.raises(AuthorizationFailed, match="Not your role"):
        project.rename_class("tram", "streetcar")
    refusing[:] = [lambda *asked: Refused("Only to look at") if asked[2] else None]
    assert add_lock()["reason"] == "Only to look at"
