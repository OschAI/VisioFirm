"""The sample project, on each interface, and what an account remembers of the guided tours."""

from __future__ import annotations

import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from visiofirm.services.sample_images import CLASSES, SCENES, SIZE

DONE = [scene for scene in SCENES if scene.done]
OPEN = [scene for scene in SCENES if not scene.done]


@pytest.fixture(scope="module")
def app():
    import visiofirm
    from visiofirm.accounts.user import init_db

    init_db()
    built = visiofirm.create_app()
    with TestClient(built):
        yield built


@pytest.fixture
def join(app):
    """A new account's client."""
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username

    def make(name: str) -> TestClient:
        create_user("Sam", "Ple", name, f"{name}@sample.test", "pw-long-enough", "")
        key = generate_api_key(get_user_by_username(name).id)
        return TestClient(
            app,
            base_url="http://testserver/api/v1",
            headers={"Authorization": f"Bearer {key}"},
            raise_server_exceptions=False,
        )

    return make


def _sample(client: TestClient, status: int = 200, **body: str | None) -> dict:
    answer = client.post("/projects/sample", json=body)
    assert answer.status_code == status, answer.text
    return answer.json()


def _tool(client: TestClient, name: str, **arguments) -> dict:
    return client.post(f"/agent/tools/{name}", json={"arguments": arguments}).json()["structuredContent"]


def test_some_pictures_are_labelled_and_the_others_have_suggestions(join) -> None:
    client = join("smfirst")
    made = _sample(client)
    assert made["created"]
    detail = client.get(f"/projects/{made['project']}").json()
    assert detail["setup_type"] == "Bounding Box" and tuple(detail["classes"]) == CLASSES
    for scene in SCENES:
        found = client.get(f"/projects/{made['project']}/images/{scene.filename}/annotations").json()
        suggested = [item for item in scene.items if item.confidence is not None]
        assert len(found["annotations"]) == (len(scene.items) if scene.done else 0)
        assert len(found["predictions"]) == (0 if scene.done else len(suggested))
        for shown, item in zip(
            found["annotations"] or found["predictions"], scene.items if scene.done else suggested
        ):
            assert shown["label"] == item.label
            assert shown["bbox"] == [item.box.x, item.box.y, item.box.width, item.box.height]
    images = client.get(f"/projects/{made['project']}/images").json()
    assert {(image["width"], image["height"]) for image in images} == {SIZE}
    assert sum(image["reviewed"] for image in images) == len(DONE)
    # Something is left to draw, and something to accept, whichever picture a tour opens on.
    assert any(item.confidence is None for scene in OPEN for item in scene.items)


def test_every_box_lies_in_its_picture() -> None:
    for scene in SCENES:
        for item in scene.items:
            assert 0 <= item.box.x and item.box.x + item.box.width <= SIZE[0], (scene.filename, item)
            assert 0 <= item.box.y and item.box.y + item.box.height <= SIZE[1], (scene.filename, item)


def test_asking_again_opens_the_one_you_have(join) -> None:
    client = join("smagain")
    first = _sample(client)
    assert _sample(client) == {"project": first["project"], "created": False}
    # An archived one was put away, and a deleted one is gone: both make room for a new one.
    assert client.post(f"/projects/{first['project']}/archive").status_code == 200
    second = _sample(client)
    assert second["created"] and second["project"] != first["project"]
    assert client.delete(f"/projects/{second['project']}").status_code in (200, 204)
    assert _sample(client)["created"]


def test_a_project_of_your_own_with_that_name_is_not_taken_for_it(join) -> None:
    client = join("smnamed")
    for name in ("Sample project", "Sample project 2026"):
        body = {"name": name, "setup_type": "Bounding Box", "classes": ["mine"]}
        assert client.post("/projects", json=body).status_code == 201
    made = _sample(client)
    assert made["created"] and made["project"] not in ("Sample_project", "Sample_project_2026")
    assert client.get(f"/projects/{made['project']}").json()["name"] == "Sample project"


@pytest.mark.parametrize("broken", [False, True])
def test_asked_for_at_the_same_time_there_is_one_and_it_is_full(join, monkeypatch, broken) -> None:
    """The first to fill it waits a moment for the others, which must wait for it; it may even fail."""
    from visiofirm.services import sample_project

    client = join(f"smrace{broken}".lower())
    fill, others = sample_project.fill, threading.Barrier(2)
    fills: list[str] = []

    def slowly(repo) -> None:
        fills.append(repo.folder)
        with pytest.raises(threading.BrokenBarrierError):
            others.wait(timeout=0.5)  # nobody else gets this far
        others.reset()
        if broken and len(fills) == 1:
            raise OSError("disk full")
        fill(repo)

    monkeypatch.setattr(sample_project, "fill", slowly)

    def ask(_: int) -> tuple[int, dict, int]:
        answer = client.post("/projects/sample", json={})
        body = answer.json()
        seen = client.get(f"/projects/{body.get('project')}/images")
        return answer.status_code, body, len(seen.json()) if seen.status_code == 200 else 0

    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(ask, range(4)))
    good = [(body, pictures) for status, body, pictures in answers if status == 200]
    assert len(good) == (3 if broken else 4), answers
    assert len({body["project"] for body, _ in good}) == 1
    assert sum(body["created"] for body, _ in good) == 1
    assert {pictures for _, pictures in good} == {len(SCENES)}
    assert len(client.get("/projects").json()) == 1


def test_two_people_each_get_their_own(join) -> None:
    one, two = join("smone"), join("smtwo")
    assert _sample(one)["project"] != _sample(two)["project"]


def test_it_goes_to_the_workspace_you_work_in(join) -> None:
    owner, viewer = join("smowner"), join("smviewer")
    org = owner.post("/orgs", json={"name": "Sample Lab"}).json()["slug"]
    owner.put(f"/orgs/{org}/members", json={"username": "smviewer", "role": "viewer"})
    assert owner.patch("/me/preferences", json={"workspace": org}).status_code == 200
    made = _sample(owner)
    assert owner.get(f"/projects/{made['project']}").json()["org"] == org
    # Named, a personal workspace has a sample of its own.
    assert _sample(viewer, org=org, status=403)["detail"]
    assert viewer.patch("/me/preferences", json={"workspace": org}).status_code == 200
    _sample(viewer, status=403)
    assert len(viewer.get("/projects").json()) == 1  # the owner's, and none was made


def test_a_read_only_token_makes_none(app, join) -> None:
    from visiofirm.accounts import tokens
    from visiofirm.accounts.user import get_user_by_username

    join("smreader")
    secret, _ = tokens.create(get_user_by_username("smreader").id, "read", scopes=["read"])
    reader = TestClient(
        app, base_url="http://testserver/api/v1", headers={"Authorization": f"Bearer {secret}"}
    )
    _sample(reader, status=403)


def test_it_needs_no_model_stack(join, monkeypatch) -> None:
    for module in ("torch", "ultralytics", "transformers"):
        monkeypatch.setitem(sys.modules, module, None)  # importing one now fails
    assert _sample(join("smnomodels"))["created"]


def test_a_sample_that_could_not_be_filled_is_removed(join, monkeypatch) -> None:
    from visiofirm.services import sample_project

    def fails(repo) -> None:
        raise OSError("disk full")

    client = join("smbroken")
    monkeypatch.setattr(sample_project, "fill", fails)
    _sample(client, status=500)
    assert client.get("/projects").json() == []
    monkeypatch.undo()
    assert _sample(client)["created"]  # nothing left in its place


def test_the_tool_opens_the_one_you_have_too(app, join) -> None:
    client = join("smtools")
    made = _tool(client, "create_sample_project")
    assert made["created"]
    assert _tool(client, "create_sample_project") == {"project": made["project"], "created": False}


def test_a_new_account_is_offered_a_tour_and_an_older_one_is_not(join) -> None:
    from visiofirm import preferences

    client = join("smnewcomer")
    assert client.get("/me/preferences").json()["offer_tour"] is True
    seen = client.patch("/me/preferences", json={"offer_tour": False, "tours_seen": ["dashboard"]}).json()
    assert seen["offer_tour"] is False and seen["tours_seen"] == ["dashboard"]
    # What was seen is no setting: going back to the defaults does not offer the tour again.
    kept = client.delete("/me/preferences").json()
    assert kept["offer_tour"] is False and kept["tours_seen"] == ["dashboard"]
    kept = _tool(client, "set_preferences", reset=True)
    assert kept["offer_tour"] is False and kept["tours_seen"] == ["dashboard"]
    # An account from before the tours has nothing stored, which offers nothing.
    assert preferences.Preferences().offer_tour is False
