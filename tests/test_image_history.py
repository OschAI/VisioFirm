"""An image's history: every save, whoever or whatever wrote it."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from pathlib import Path

import keyboard_fixtures
import pytest
from fastapi.testclient import TestClient

from tests.test_annotation_sets import BOX, _png
from visiofirm.config import get_settings
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.repository import ProjectRepository
from visiofirm.schemas import AnnotationIn

api = keyboard_fixtures.api

pytestmark = pytest.mark.slow


# ------------------------------------------------------------------- the history
def test_history_lists_every_save_under_the_blind_rule(api) -> None:
    client, who = api
    ann, mate, lead = who["keyann"], who["keymate"], who["keylead"]
    image = "projects/Keyed/images/img0.png"
    for person in (ann, mate):
        made = client.post(f"{image}/sets", json={}, headers=person).json()
        body = {"annotations": [{"label": "car", **BOX}], "submit": person is mate}
        client.put(f"projects/Keyed/sets/{made['id']}/annotations", json=body, headers=person)
    body = {"annotations": [{"label": "car", **BOX}, {"label": "dog", **BOX}]}
    client.put(f"{image}/annotations", json={**body, "draft": True}, headers=lead)
    client.put(f"{image}/annotations", json=body, headers=lead)

    seen = client.get(f"{image}/history", headers=ann).json()["saves"]
    assert [(s["action"], s["owner"], s["objects"], s["hidden"], s["mine"]) for s in seen] == [
        ("approved", None, 2, False, False),
        ("draft", None, 2, False, False),
        ("submitted", "Keymate Keys", 1, True, False),
        ("started", "Keymate Keys", 0, True, False),
        ("draft", "Keyann Keys", 1, False, True),
        ("started", "Keyann Keys", 0, False, True),
    ]
    assert all(s["user"] and s["initials"] and not s["agent"] for s in seen)
    led = client.get(f"{image}/history?limit=3", headers=lead).json()["saves"]
    assert len(led) == 3 and not any(s["hidden"] for s in led)
    # A discarded pass takes its saves with it.
    own = next(s["set_id"] for s in seen if s["mine"])
    client.delete(f"projects/Keyed/sets/{own}", headers=ann)
    left = client.get(f"{image}/history", headers=ann).json()["saves"]
    assert [s["action"] for s in left] == ["approved", "draft", "submitted", "started"]


def test_a_returned_image_says_so(api) -> None:
    client, who = api
    image = "projects/Keyed/images/img1.png"
    client.patch("projects/Keyed/settings", json={"workflow": {"review": "all"}}, headers=who["keylead"])
    client.put(f"{image}/annotations", json={"annotations": [{"label": "car", **BOX}]}, headers=who["keyann"])
    client.post(f"{image}/review", json={"decision": "reject", "comment": "Loose"}, headers=who["keylead"])
    saves = client.get(f"{image}/history", headers=who["keylead"]).json()["saves"]
    assert [(s["action"], s["user"]) for s in saves] == [
        ("returned", "Keylead Keys"),
        ("submitted", "Keyann Keys"),
    ]


def _open(name: str) -> ProjectRepository:
    return ProjectRepository.open(get_settings().projects_dir / name)


def _image_id(repo: ProjectRepository, name: str) -> int:
    return repo.images.ids_named([name])[name]


def _saves(client: TestClient, headers: dict[str, str], image: str, project: str) -> list[tuple[str, int]]:
    found = client.get(f"projects/{project}/images/{image}/history", headers=headers).json()["saves"]
    return [(save["action"], save["objects"]) for save in reversed(found)]


@pytest.fixture
def logged(api) -> tuple[TestClient, dict[str, str], str, list[str], Callable[..., None]]:
    """A project of four pictures with no history; `predict(image, *labels)` proposes boxes on one."""
    client, who = api
    lead = who["keylead"]
    name = f"Logged{uuid.uuid4().hex[:6]}"
    body = {"name": name, "setup_type": "Bounding Box", "classes": ["car", "dog", "bus"]}
    assert client.post("projects", json=body, headers=lead).status_code == 201
    names = [f"log{i}.png" for i in range(4)]
    files = [("files", (name, _png(i), "image/png")) for i, name in enumerate(names)]
    client.post(f"projects/{name}/images", files=files, headers=lead)

    def predict(image: str, *labels: str) -> None:
        found = [{"label": name, "confidence": 0.9, **BOX} for name in labels]
        url = f"projects/{name}/images/{image}/predictions"
        assert client.put(url, json={"predictions": found}, headers=lead).status_code == 200

    return client, lead, name, names, predict


def test_history_has_what_was_accepted_or_trusted_in_bulk(logged) -> None:
    """Everything that changes an image's annotation is in its history, whoever or whatever wrote it."""
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.services.annotating import proposals

    client, lead, name, names, predict = logged
    # Predictions alone are no one's annotation; accepting them in bulk is.
    predict(names[0], "car", "dog")
    predict(names[1], "car")
    assert _saves(client, lead, names[0], name) == []
    accepted = client.post(f"projects/{name}/predictions/accept", json={"min_confidence": 0.5}, headers=lead)
    assert accepted.json()["accepted"] == 3
    assert _saves(client, lead, names[0], name) == [("accepted", 2)]
    assert _saves(client, lead, names[1], name) == [("accepted", 1)]
    assert _saves(client, lead, names[2], name) == []

    # Discarding says nothing; trusting a confidence logs each image with a proposal.
    predict(names[2], "bus")
    predict(names[3], "bus")
    repo = _open(name)
    proposals.discard(repo, AnnotationScope(image_ids=[_image_id(repo, names[3])]))
    assert proposals.trust(repo, user_id=get_user_by_username("keylead").id, min_confidence=0.5) == 1
    assert _saves(client, lead, names[2], name) == [("accepted", 1)]
    assert _saves(client, lead, names[3], name) == []


def test_history_has_single_edits_and_not_a_dropped_proposal(logged) -> None:
    client, lead, name, names, predict = logged
    predict(names[0], "car", "dog")
    accepted = client.post(f"projects/{name}/predictions/accept", json={"min_confidence": 0.5}, headers=lead)
    assert accepted.status_code == 200, accepted.text
    # One object changed, one deleted, and a proposal accepted or dropped on its own.
    drawn = client.get(f"projects/{name}/images/{names[0]}/annotations", headers=lead).json()
    first, second = drawn["annotations"]
    client.patch(f"projects/{name}/annotations/{first['id']}", json={"label": "bus"}, headers=lead)
    client.delete(f"projects/{name}/annotations/{second['id']}", headers=lead)
    assert _saves(client, lead, names[0], name) == [("accepted", 2), ("edited", 2), ("edited", 1)]
    predict(names[3], "car", "car")
    one, *_ = client.get(f"projects/{name}/images/{names[3]}/annotations", headers=lead).json()["predictions"]
    client.delete(f"projects/{name}/annotations/{one['id']}", headers=lead)
    assert _saves(client, lead, names[3], name) == []


def test_history_has_relabels_merges_and_deleted_classes(logged) -> None:
    """The sets such a write changes have it too."""
    from visiofirm.services.annotating import many

    client, lead, name, names, predict = logged
    predict(names[1], "car")
    accepted = client.post(f"projects/{name}/predictions/accept", json={"min_confidence": 0.5}, headers=lead)
    assert accepted.status_code == 200, accepted.text
    repo = _open(name)
    # A relabel of many, a class folded into another and one deleted: the sets they change too.
    made = client.post(f"projects/{name}/images/{names[1]}/sets", json={}, headers=lead).json()
    mine = {"annotations": [{"label": "dog", **BOX}]}
    client.put(f"projects/{name}/sets/{made['id']}/annotations", json=mine, headers=lead)
    cars = AnnotationScope(image_ids=[_image_id(repo, names[1])], labels=["car"])
    many.relabel_many(repo, "bus", cars)
    merge = {"sources": ["dog"], "target": "bus"}
    assert client.post(f"projects/{name}/classes/merge", json=merge, headers=lead).status_code == 200
    gone = client.delete(f"projects/{name}/classes/bus?delete_annotations=true", headers=lead)
    assert gone.status_code == 200
    assert _saves(client, lead, names[1], name) == [
        ("accepted", 1),
        ("started", 0),
        ("draft", 1),
        ("edited", 1),  # the relabel
        ("edited", 1),  # "dog" became "bus" in the set
        ("edited", 0),  # "bus" was deleted from the final annotation
        ("edited", 0),  # and from the set
    ]


def test_history_has_the_deletion_of_every_annotation(logged) -> None:
    """Of the images that had one, and no other."""
    client, lead, name, names, predict = logged
    predict(names[2], "bus")
    accepted = client.post(f"projects/{name}/predictions/accept", json={"min_confidence": 0.5}, headers=lead)
    assert accepted.status_code == 200, accepted.text
    # Every annotation of an image, and not of one that had none.
    client.put(
        f"projects/{name}/images/{names[2]}/annotations",
        json={"annotations": [{"label": "car", **BOX}]},
        headers=lead,
    )
    client.delete(f"projects/{name}/annotations", headers=lead)
    assert _saves(client, lead, names[2], name)[-1] == ("edited", 0)
    assert _saves(client, lead, names[3], name) == []


def test_history_has_imports_merges_and_undone_agents(logged, tmp_path: Path) -> None:
    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.core.actor import Actor, acting_as
    from visiofirm.services.annotating import parsing
    from visiofirm.services.imports.project import import_annotations
    from visiofirm.services.versions import branches, committing, merging

    client, lead, project, names, _predict = logged
    user = get_user_by_username("keylead").id
    repo, name = _open(project), names[3]
    image = f"projects/{project}/images/{name}"
    client.post(f"projects/{project}/classes", json={"classes": ["car"]}, headers=lead)
    (tmp_path / "classes.txt").write_text("car\n")
    (tmp_path / "log3.txt").write_text("0 0.5 0.5 0.4 0.4\n")
    with acting_as(Actor(user_id=user)):
        assert import_annotations(repo, tmp_path) == 1
    assert _saves(client, lead, name, project) == [("imported", 1)]

    with acting_as(Actor(user_id=user)):
        committing.commit(repo, "one box")
        branches.create_branch(repo, "more")
        boxes = parsing.parse(repo, [AnnotationIn(label="car", **BOX)])
        branches.write_branch(repo, "more", _image_id(repo, name), boxes)
        committing.commit(repo, "another box", branch="more")
        merging.merge(repo, "more")
    assert _saves(client, lead, name, project) == [("imported", 1), ("merged", 1)]
    assert client.get(f"{image}/history", headers=lead).json()["saves"][0]["user"] == "Keylead Keys"

    # An agent's accept is logged as its own, and undoing the session says so; undoing proposals does not.
    for accepts in (True, False):
        before = _saves(client, lead, name, project)
        session = client.post(
            "agent/sessions", json={"project": project, "channel": "mcp"}, headers=lead
        ).json()["id"]
        agent = {**lead, "X-VisioFirm-Agent-Session": session}

        def tool(called: str, **arguments: object) -> None:
            body = {"arguments": {"project": project, **arguments}}
            assert not client.post(f"agent/tools/{called}", json=body, headers=agent).json().get("isError")  # noqa: B023

        tool("write_predictions", image=name, predictions=[{"label": "car", "confidence": 0.7, **BOX}])
        if accepts:
            tool("accept_predictions", images=[name], confirm=True)
            latest = client.get(f"{image}/history", headers=lead).json()["saves"][0]
            assert (latest["action"], latest["agent"], latest["objects"]) == ("accepted", True, 2)
        undone = client.post(
            f"projects/{project}/agent-sessions/{session}/undo", json={}, headers=lead
        ).json()
        assert undone["restored"]
        added = [("accepted", 2), ("restored", 1)] if accepts else []
        assert _saves(client, lead, name, project) == [*before, *added]


# ----------------------------------------------------------------------- the SDK
def test_history_counts_the_objects_of_every_task(api) -> None:
    """A change made through one task is logged with what the whole image holds."""
    client, who = api
    lead = who["keylead"]
    tasks = [
        {"key": "box", "name": "Boxes", "type": "box", "classes": ["car", "van"]},
        {"key": "area", "name": "Areas", "type": "polygon", "classes": ["road", "grass"]},
    ]
    body = {"name": "CountedTasks", "setup_type": "Multi-task", "tasks": tasks}
    assert client.post("projects", json=body, headers=lead).status_code == 201
    client.post(
        "projects/CountedTasks/images", files=[("files", ("a.png", _png(0), "image/png"))], headers=lead
    )
    image = "projects/CountedTasks/images/a.png"
    road = {"label": "road", "task": "area", "segmentation": [10, 10, 60, 10, 60, 60]}
    boxes = [{"label": "car", "task": "box", **BOX}, {"label": "van", "task": "box", **BOX}]
    draft = {"draft": True, "annotations": [*boxes, road]}
    assert client.put(f"{image}/annotations", json=draft, headers=lead).status_code == 200
    one = {"draft": True, "annotations": [{"label": "van", **BOX}]}
    assert client.put(f"{image}/annotations?task=box", json=one, headers=lead).status_code == 200
    merge = {"sources": ["van"], "target": "car"}
    assert (
        client.post("projects/CountedTasks/classes/merge?task=box", json=merge, headers=lead).status_code
        == 200
    )
    gone = client.delete("projects/CountedTasks/classes/car?task=box&delete_annotations=true", headers=lead)
    assert gone.status_code == 200
    assert _saves(client, lead, "a.png", "CountedTasks") == [
        ("draft", 2),
        ("edited", 2),
        ("edited", 1),
    ]
