"""An approval that reaches the server twice: a second press, a lost answer, two tabs."""

from __future__ import annotations

import io
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor, wait

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from visiofirm import events
from visiofirm.accounts.user import get_user_by_username
from visiofirm.config import get_settings
from visiofirm.db.repository import ProjectRepository
from visiofirm.schemas.workflow import ReviewDecision
from visiofirm.services import workflow

pytestmark = pytest.mark.slow

BOX = {"label": "car", "x": 4, "y": 4, "width": 20, "height": 20}


@pytest.fixture(scope="module")
def shared(cache_dir):
    """A client for a shared project of four images whose lead reviews their own work, and its path."""
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, init_db

    init_db()
    create_user("Lead", "Team", "twicelead", "lead@twice.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("twicelead").id)
    picture = io.BytesIO()
    Image.new("RGB", (48, 40)).save(picture, format="PNG")
    with TestClient(visiofirm.create_app(), headers={"Authorization": f"Bearer {key}"}) as client:
        client.base_url = client.base_url.join("/api/v1/")
        org = client.post("orgs", json={"name": "Sent Twice Lab"}).json()["slug"]
        made = client.post(
            "projects", json={"name": "Twice", "setup_type": "Bounding Box", "classes": ["car"], "org": org}
        )
        path = f"projects/{made.json()['name']}"
        files = [
            ("files", (name, picture.getvalue(), "image/png"))
            for name in ("a.png", "b.png", "c.png", "d.png")
        ]
        assert client.post(f"{path}/images", files=files).status_code < 300
        workflow = {"review": "all", "self_review": True}
        assert client.patch(f"{path}/settings", json={"workflow": workflow}).status_code == 200
        yield client, path


def _approve(client: TestClient, path: str, name: str, boxes: list[dict], **seen: str) -> str:
    """Approve the image as a page that saw it at ``stage``; the stage it is at after that."""
    saved = client.put(f"{path}/images/{name}/annotations", json={"annotations": boxes, **seen})
    assert saved.status_code == 200, saved.text
    [image] = [image for image in client.get(f"{path}/images").json() if image["filename"] == name]
    assert image["reviewed"] is (image["stage"] == "done")
    return image["stage"]


def test_a_submission_sent_twice_is_not_its_own_review(shared) -> None:
    client, path = shared
    # An image without objects has the same ETag before and after: only the stage tells the two apart.
    for boxes in ([], [], [BOX]):
        assert _approve(client, path, "a.png", boxes, stage="in_progress") == "submitted"
    assert _approve(client, path, "a.png", [BOX], stage="new") == "submitted"
    assert _approve(client, path, "a.png", [BOX], stage="submitted") == "done"


def test_an_approval_that_names_no_stage_accepts_as_before(shared) -> None:
    client, path = shared
    assert _approve(client, path, "b.png", [BOX]) == "submitted"
    assert _approve(client, path, "b.png", [BOX]) == "done"


def test_a_tool_call_sent_again_is_not_its_own_review(shared) -> None:
    """The MCP tool and the batch request take the stage of each image."""
    client, path = shared
    assert _approve(client, path, "c.png", [], stage="new") == "submitted"

    def call(**seen: dict[str, str]) -> str:
        arguments = {"project": path.split("/")[1], "annotations": {"c.png": [BOX]}, "confirm": True, **seen}
        said = client.post("agent/tools/save_annotations", json={"arguments": arguments}).json()
        assert not said["isError"], said["content"]
        [image] = [image for image in client.get(f"{path}/images").json() if image["filename"] == "c.png"]
        return image["stage"]

    assert call(stage={"c.png": "new"}) == "submitted"
    assert call(stage={"c.png": "submitted"}) == "done"
    body = {"annotations": {"c.png": []}, "stage": {"a.png": "new"}}
    refused = client.post(f"{path}/annotations/batch", json=body)
    assert refused.status_code == 422 and "stage names images" in refused.text


def test_an_acceptance_during_a_save_comes_before_or_after_it(shared, monkeypatch) -> None:
    client, path = shared
    assert _approve(client, path, "d.png", [], stage="new") == "submitted"
    repo = ProjectRepository.open(get_settings().projects_dir / path.split("/")[1])
    image_id = repo.images.named("d.png").image_id
    lead = get_user_by_username("twicelead").id
    read = workflow.rows.stages_of
    accepted = []

    with ThreadPoolExecutor(1) as reviewer:

        def read_then_accepted(project_id: int, images: Collection[int]):
            found = read(project_id, images)
            if not accepted:
                decision = ReviewDecision(decision="accept")
                accepted.append(None)
                accepted.append(reviewer.submit(workflow.review, repo, image_id, lead, decision))
                # Held up until the save is stored; without that, it is done well within this.
                wait([accepted[1]], timeout=1)
            return found

        monkeypatch.setattr(workflow.rows, "stages_of", read_then_accepted)
        # The stage and the mark agree at the end of the save, or the acceptance is still to come.
        saved = client.put(f"{path}/images/d.png/annotations", json={"annotations": [BOX], "stage": "new"})
        assert saved.status_code == 200, saved.text
        assert accepted[1].result(timeout=30).stage == "done"
    [image] = [image for image in client.get(f"{path}/images").json() if image["filename"] == "d.png"]
    assert (image["stage"], image["reviewed"]) == ("done", True)


def test_a_save_whose_stage_cannot_be_written_stores_and_announces_nothing(shared, monkeypatch) -> None:
    client, path = shared
    before = client.get(f"{path}/images/b.png/annotations").json()
    heard = []
    monkeypatch.setattr(events, "_deliver", heard.append)

    def fails(*_: object, **__: object) -> None:
        raise RuntimeError("no stage")

    monkeypatch.setattr(workflow, "saved", fails)
    failed = client.put(f"{path}/images/b.png/annotations", json={"annotations": [BOX, BOX]})
    assert failed.status_code == 500
    assert client.get(f"{path}/images/b.png/annotations").json() == before
    assert heard == []
