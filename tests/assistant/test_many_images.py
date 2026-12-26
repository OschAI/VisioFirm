"""What reaches many images at once: who may do it, and whose work it is."""

from __future__ import annotations

import itertools

import pytest

from tests.assistant.people import Person, new_project
from tests.assistant.stubs import stub_models

NAMES = ["i0.png", "i1.png"]
GUESS = {"label": "car", "bbox": [4, 4, 20, 20], "confidence": 0.6}
REJECT = {
    "discard_predictions": {},
    "delete_annotations": {"kind": "predictions"},
    "bulk_images": {"action": "discard_predictions"},
}
_numbers = itertools.count()


@pytest.fixture
def project(people: dict[str, Person], org: str) -> str:
    """Two images with one suggestion each."""
    name = new_project(people["owner"], org, f"Many{next(_numbers)}")
    for image in NAMES:
        people["owner"].call("write_predictions", project=name, image=image, predictions=[GUESS])
    return name


def _left(owner: Person, project: str) -> list[int]:
    found = [owner.call("get_annotations", project=project, image=image) for image in NAMES]
    return [guess["id"] for one in found for guess in one["predictions"]]


@pytest.mark.parametrize("tool", REJECT)
def test_rejecting_on_several_images_is_reviewing(people, project, tool) -> None:
    owner = people["owner"]
    writer = owner.with_token(scopes=("read", "write"))
    told = writer.refused(tool, project=project, images=NAMES, **REJECT[tool], confirm=True)
    assert "review scope" in told and len(_left(owner, project)) == 2
    reviewer = owner.with_token(scopes=("read", "write", "review"))
    reviewer.call(tool, project=project, images=NAMES, **REJECT[tool], confirm=True)


@pytest.mark.parametrize("tool", REJECT)
def test_rejecting_on_one_image_is_annotating(people, project, tool) -> None:
    writer = people["owner"].with_token(scopes=("read", "write"))
    writer.call(tool, project=project, images=NAMES[:1], **REJECT[tool], confirm=True)


def test_the_images_count_whatever_names_them(people, project) -> None:
    owner = people["owner"]
    writer = owner.with_token(scopes=("read", "write"))
    ids = _left(owner, project)
    for scope in ({}, {"classes": ["car"]}, {"origin": "*"}, {"annotation_ids": ids}):
        assert "review scope" in writer.refused("discard_predictions", project=project, **scope, confirm=True)
    writer.call("discard_predictions", project=project, annotation_ids=ids[:1], confirm=True)
    assert _left(owner, project) == ids[1:]


def test_the_depth_of_a_whole_project_asks_for_write(people, org, monkeypatch) -> None:
    stub_models(monkeypatch)
    owner = people["owner"]
    name = new_project(owner, org, f"Deep{next(_numbers)}", "3D Bounding Box")
    for person in (people["viewer"], owner.with_token(scopes=("read",))):
        person.refused("estimate_depth", project=name, all_images=True)
    owner.with_token(scopes=("read", "write")).call("estimate_depth", project=name, all_images=True)


def test_what_a_bulk_job_does_is_the_agents_and_can_be_undone(people, project) -> None:
    owner = people["owner"]
    session = owner.client.post("/agent/sessions", json={"project": project, "channel": "mcp"}).json()["id"]
    agent = owner.in_session(session)
    job = agent.call("bulk_images", project=project, action="accept_predictions", images=NAMES, confirm=True)
    assert agent.call("wait_job", job_id=job["job_id"], timeout=20)["state"] == "completed"
    assert not _left(owner, project)
    assert len(agent.call("undo_my_session", project=project, confirm=True)["restored"]) == 2
    assert len(_left(owner, project)) == 2
