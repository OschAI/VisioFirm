"""The editor saves a draft after each edit: what that does to the log of an image, its stage and the webhooks."""

from __future__ import annotations

import json
from datetime import timedelta

import keyboard_fixtures
import pytest

from tests import webhooking
from tests.test_annotation_sets import BOX, _png
from tests.webhooking import new_hook, new_project, until
from visiofirm import events
from visiofirm.db import saves
from visiofirm.services.webhooks import queueing

api = keyboard_fixtures.api
install, receiver, names = webhooking.install, webhooking.receiver, webhooking.names

pytestmark = pytest.mark.slow

CAR = {"label": "car", **BOX}
DOG = {"label": "dog", **BOX}


def _image(client, headers: dict, name: str) -> str:
    """The path of a new image of the shared project."""
    files = [("files", (name, _png(len(name)), "image/png"))]
    assert client.post("projects/Keyed/images", files=files, headers=headers).json()["added"] == 1
    return f"projects/Keyed/images/{name}"


# ------------------------------------------------------------------- the log
def test_the_drafts_of_one_sitting_are_one_save_in_the_history(api) -> None:
    client, who = api
    image = _image(client, who["keylead"], "sitting.png")

    def draft(person: str, *shapes: dict) -> None:
        body = {"annotations": list(shapes), "draft": True}
        assert client.put(f"{image}/annotations", json=body, headers=who[person]).status_code == 200

    def logged() -> list[tuple[str, str, int]]:
        found = client.get(f"{image}/history", headers=who["keylead"]).json()["saves"]
        return [(save["action"], save["user"], save["objects"]) for save in found]

    for shapes in ([CAR], [CAR, DOG], [CAR, DOG]):
        draft("keyann", *shapes)
    assert logged() == [("draft", "Keyann Keys", 2)]
    draft("keylead", CAR)
    draft("keyann", CAR, DOG)
    assert [(user, objects) for _, user, objects in logged()] == [
        ("Keyann Keys", 2),
        ("Keylead Keys", 1),
        ("Keyann Keys", 2),
    ]
    client.put(f"{image}/annotations", json={"annotations": [CAR]}, headers=who["keylead"])
    draft("keylead", CAR, DOG)
    draft("keylead", CAR)
    assert [action for action, *_ in logged()][:2] == ["draft", "approved"] and len(logged()) == 5


def test_the_drafts_of_a_pass_are_logged_apart_from_the_final_ones(api) -> None:
    client, who = api
    image, ann = _image(client, who["keylead"], "passes.png"), who["keyann"]
    made = client.post(f"{image}/sets", json={}, headers=ann).json()
    for shapes in ([CAR], [CAR, DOG]):
        client.put(f"{image}/annotations", json={"annotations": shapes, "draft": True}, headers=ann)
        client.put(f"projects/Keyed/sets/{made['id']}/annotations", json={"annotations": shapes}, headers=ann)
    logged = client.get(f"{image}/history", headers=ann).json()["saves"]
    assert [(save["action"], save["set_id"], save["objects"]) for save in logged] == [
        ("draft", made["id"], 2),
        ("draft", None, 2),
        ("started", made["id"], 0),
    ]


def test_a_draft_made_long_after_the_last_is_logged_beside_it(api, monkeypatch) -> None:
    client, who = api
    image = _image(client, who["keylead"], "later.png")
    monkeypatch.setattr(saves, "DRAFTS_GO_ON", timedelta(0))
    for _ in range(2):
        client.put(f"{image}/annotations", json={"annotations": [CAR], "draft": True}, headers=who["keyann"])
    assert len(client.get(f"{image}/history", headers=who["keyann"]).json()["saves"]) == 2


def test_a_draft_says_that_it_goes_on_from_the_same_persons_last(api, monkeypatch) -> None:
    client, who = api
    image = _image(client, who["keylead"], "told.png")
    heard: list[events.Event] = []
    monkeypatch.setattr(events, "_subscribers", [("annotations.saved", heard.append)])

    def save(person: str, *, draft: bool = True) -> dict[str, object]:
        body = {"annotations": [CAR], "draft": draft}
        assert client.put(f"{image}/annotations", json=body, headers=who[person]).status_code == 200
        return heard[-1].details

    alone = {"count": 1, "reviewed": False}
    going_on = {**alone, "goes_on": True}
    assert [save("keyann"), save("keyann"), save("keylead"), save("keyann")] == [
        alone,
        going_on,
        alone,
        alone,
    ]
    assert save("keyann", draft=False) == {"count": 1, "reviewed": True}
    assert [save("keyann"), save("keyann")] == [alone, going_on]


# --------------------------------------------------------------------- the stage
def test_a_draft_neither_submits_nor_takes_an_approval_back(api) -> None:
    client, who = api
    image, ann = _image(client, who["keylead"], "stage.png"), who["keyann"]
    draft = {"annotations": [CAR], "draft": True}

    def seen() -> tuple[str, bool]:
        page = client.get("projects/Keyed/images/page", headers=ann).json()["items"]
        found = next(one for one in page if one["filename"] == "stage.png")
        return found["stage"], client.get(f"{image}/annotations", headers=ann).json()["reviewed"]

    assert seen() == ("new", False)
    client.put(f"{image}/annotations", json=draft, headers=ann)
    assert seen() == ("in_progress", False)
    client.put(f"{image}/annotations", json={"annotations": [CAR]}, headers=ann)
    approved = seen()
    assert approved == ("done", True)
    client.put(f"{image}/annotations", json=draft, headers=ann)
    assert seen() == approved


# ------------------------------------------------------------------ the webhooks
@pytest.fixture
def drafting(install, receiver):
    client = install["client"]
    folder = new_project(client)
    hook = new_hook(client, folder, receiver.url)

    def save(count: int, *, draft: bool) -> None:
        shapes = [{"label": "car", "bbox": [2 + at, 2, 10, 10]} for at in range(count)]
        body = {"annotations": shapes, "draft": draft}
        assert client.put(f"/projects/{folder}/images/im0.png/annotations", json=body).status_code == 200

    def rows() -> list[dict]:
        return client.get(f"/webhooks/{hook['id']}/deliveries").json()

    def told() -> list[tuple[int, bool]]:
        found = [json.loads(request["body"])["data"] for request in receiver.requests]
        return [(data["count"], data["reviewed"]) for data in found]

    return save, rows, told


def test_drafts_one_after_another_are_told_once_as_the_last(drafting, receiver, monkeypatch) -> None:
    monkeypatch.setattr(queueing, "DRAFTS_TOLD_AFTER", timedelta(seconds=2))
    save, rows, told = drafting
    for count in (1, 2, 3):
        save(count, draft=True)
    assert [row["status"] for row in rows()] == ["pending"] and told() == []
    until(told)
    assert told() == [(3, False)]
    request = receiver.requests[0]
    assert json.loads(request["body"])["data"] == {"count": 3, "reviewed": False}
    assert json.loads(request["body"])["id"] == request["headers"]["x-visiofirm-delivery"]
    until(lambda: [row["status"] for row in rows()] == ["success"])
    save(1, draft=True)
    assert [row["status"] for row in rows()] == ["pending", "success"]


def test_an_approval_is_told_at_once_in_place_of_the_drafts_before_it(drafting) -> None:
    save, rows, told = drafting
    save(1, draft=True)
    save(2, draft=False)
    until(told)
    assert told() == [(2, True)] and len(rows()) == 1
