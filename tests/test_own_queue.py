"""While images are assigned to a person, their queue is those: the grid, the count and the next one agree."""

from __future__ import annotations

import io
import uuid

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import insert, update

from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import get_user_by_username
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image, review_assignment
from visiofirm.domain import VideoRecord
from visiofirm.sdk import Client

pytestmark = pytest.mark.slow

BOX = {"label": "car", "x": 4, "y": 4, "width": 20, "height": 20}


@pytest.fixture(scope="module")
def people(cache_dir):
    """A lead, an annotator and a reviewer, each with a client, and the organisation they share."""
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    app = visiofirm.create_app()
    clients = []
    for name in ("oqlead", "oqann", "oqrev"):
        create_user(name.title(), "Queue", name, f"{name}@oq.local", "pw", "acme")
        key = generate_api_key(get_user_by_username(name).id)
        clients.append(
            TestClient(app, base_url="http://testserver/api/v1/", headers={"Authorization": f"Bearer {key}"})
        )
    lead, ann, rev = clients
    with lead:
        org = lead.post("orgs", json={"name": "Own Queue"}).json()["slug"]
        lead.put(f"orgs/{org}/members", json={"username": "oqann", "role": "editor"})
        lead.put(f"orgs/{org}/members", json={"username": "oqrev", "role": "editor"})
        ann.reviewer = rev
        yield lead, ann, org


@pytest.fixture
def images(people, request) -> str:
    """The URL of a fresh project of four images."""
    lead, _, org = people
    name = "".join(filter(str.isalnum, request.node.name))[-40:]
    made = lead.post(
        "projects", json={"name": name, "setup_type": "Bounding Box", "classes": ["car"], "org": org}
    )
    url = f"projects/{made.json()['name']}"
    for i in range(4):
        buffer = io.BytesIO()
        Image.new("RGB", (48, 40), (60 * i, 0, 0)).save(buffer, format="PNG")
        sent = lead.post(f"{url}/images", files={"files": (f"i{i}.png", buffer.getvalue(), "image/png")})
        assert sent.status_code < 300, sent.text
    return url


def _queue(client, url) -> list[str]:
    shown = sorted(i["filename"] for i in client.get(f"{url}/images", params={"queue": "annotate"}).json())
    assert client.get(f"{url}/queue").json()["remaining"] == len(shown)
    return shown


def _assign(client, url, *names) -> None:
    given = client.post(f"{url}/assignments", json={"images": names, "to": ["oqann"]})
    assert given.status_code == 200, given.text


def _submit(client, url, name) -> None:
    saved = client.put(f"{url}/images/{name}/annotations", json={"annotations": [BOX], "draft": False})
    assert saved.status_code == 200, saved.text


@pytest.mark.parametrize("overlap", [1, 2])
def test_the_pool_follows_once_the_assigned_images_are_done(people, images, overlap) -> None:
    lead, ann, _ = people
    assert lead.patch(f"{images}/settings", json={"workflow": {"overlap": overlap}}).status_code == 200
    assert len(_queue(ann, images)) == 4
    _assign(lead, images, "i2.png")
    assert _queue(ann, images) == ["i2.png"]
    assert len(_queue(lead, images)) == (3 if overlap == 1 else 4)  # nothing was given to the lead
    assert ann.post(f"{images}/queue/next").json()["image"]["image"] == "i2.png"
    _submit(ann, images, "i2.png")
    assert _queue(ann, images) == ["i0.png", "i1.png", "i3.png"]


def test_work_that_came_back_stays_beside_what_is_assigned(people, images) -> None:
    lead, ann, _ = people
    lead.patch(f"{images}/settings", json={"workflow": {"review": "all"}})
    _submit(ann, images, "i0.png")
    sent_back = lead.post(
        f"{images}/images/i0.png/review",
        json={"decision": "reject", "comment": "Loose", "category": "inaccurate_shape"},
    )
    assert sent_back.status_code == 200, sent_back.text
    _assign(lead, images, "i1.png")
    assert _queue(ann, images) == ["i0.png", "i1.png"]


def _save_draft(client, url, name) -> None:
    saved = client.put(f"{url}/images/{name}/annotations", json={"annotations": [BOX], "draft": True})
    assert saved.status_code == 200, saved.text


@pytest.mark.parametrize("overlap", [1, 2])
def test_what_one_has_begun_stays_beside_what_is_assigned(people, images, overlap) -> None:
    lead, ann, _ = people
    lead.patch(f"{images}/settings", json={"workflow": {"overlap": overlap}})
    assert ann.post(f"{images}/queue/next").json()["image"]["image"] == "i0.png"
    _assign(lead, images, "i2.png")
    assert _queue(ann, images) == ["i0.png", "i2.png"]  # open, with nothing saved yet
    _save_draft(ann, images, "i0.png")
    assert ann.post(f"{images}/images/i0.png/release").status_code < 300
    assert _queue(ann, images) == ["i0.png", "i2.png"]
    _submit(ann, images, "i2.png")
    assert ann.post(f"{images}/queue/next").json()["image"]["image"] == "i0.png"  # before the pool


def test_a_colleague_who_looks_hides_nothing_that_was_assigned(people, images) -> None:
    lead, ann, _ = people
    _assign(lead, images, "i2.png")
    assert lead.post(f"{images}/images/i2.png/claim").status_code < 300
    assert _queue(ann, images) == ["i2.png"]


def _submit_pass(client, url, name) -> None:
    """One of several people's own annotation of an image."""
    mine = [s for s in client.get(f"{url}/images/{name}/sets").json()["sets"] if s["mine"]]
    pass_id = (mine[0] if mine else client.post(f"{url}/images/{name}/sets", json={}).json())["id"]
    sent = client.put(f"{url}/sets/{pass_id}/annotations", json={"annotations": [BOX], "submit": True})
    assert sent.status_code == 200, sent.text


@pytest.mark.parametrize("overlap", [1, 2])
def test_no_image_is_in_nobodys_queue(people, images, overlap) -> None:
    """Whoever began, was given or sent back what: everybody works off their queue, and all of it gets done."""
    lead, ann, _ = people
    rules = {"overlap": overlap, "review": "all", "self_review": False}
    assert lead.patch(f"{images}/settings", json={"workflow": rules}).status_code == 200
    _save_draft(lead, images, "i0.png")
    _save_draft(ann, images, "i1.png")
    _assign(lead, images, "i2.png")
    given = lead.post(f"{images}/assignments", json={"images": ["i3.png"], "to": ["oqlead"]})
    assert given.status_code == 200

    def left() -> list[str]:
        return [
            i["filename"]
            for i in lead.get(f"{images}/images").json()
            if i["stage"] in ("new", "in_progress", "rework")
        ]

    assert "i0.png" in _queue(lead, images) and "i1.png" in _queue(ann, images)
    sent_back = False
    for _ in range(20):
        for client in (lead, ann):
            name = (client.post(f"{images}/queue/next").json()["image"] or {}).get("image")
            if name and overlap == 1:
                _submit(client, images, name)
            elif name:
                _submit_pass(client, images, name)
        for client in (lead, ann, ann.reviewer):
            task = client.post(f"{images}/queue/next", params={"kind": "review"}).json()["image"]
            if task and not sent_back:
                sent_back = True
                body = {"decision": "reject", "comment": "Loose", "category": "inaccurate_shape"}
                assert client.post(f"{images}/images/{task['image']}/review", json=body).status_code == 200
        if not left():
            break
        assert _queue(lead, images) or _queue(ann, images), left()
    assert sent_back and left() == []


CONFIDENCES = {"i0.png": [0.9, 0.2], "i1.png": [0.3], "i2.png": [0.6, 0.58], "i3.png": [0.45, 0.02]}


def _next(client, url, order, threshold=0.5) -> str:
    asked = {"order": order, "threshold": threshold}
    name = client.post(f"{url}/queue/next", params=asked).json()["image"]["image"]
    client.post(f"{url}/images/{name}/release")
    return name


@pytest.mark.parametrize("overlap", [1, 2])
def test_an_order_asked_for_ranks_what_is_begun_among_the_rest(people, images, overlap) -> None:
    lead, ann, _ = people
    lead.patch(f"{images}/settings", json={"workflow": {"overlap": overlap, "review": "all"}})
    _save_draft(ann, images, "i3.png")  # before the suggestions, which a save would settle
    for name, confidences in CONFIDENCES.items():
        found = [{"label": "car", "bbox": [4, 4, 20, 20], "confidence": one} for one in confidences]
        sent = ann.put(
            f"{images}/images/{name}/predictions", json={"origin": "model:a", "predictions": found}
        )
        assert sent.status_code == 200, sent.text
    ranked = {
        "default": "i3.png",
        "least_confident": "i1.png",
        "margin": "i2.png",
        "no_predictions_above": "i1.png",
    }
    assert {order: _next(ann, images, order) for order in ranked} == ranked
    _assign(lead, images, "i0.png")
    assert {_next(ann, images, order, 0.95) for order in ranked} == {"i0.png"}


@pytest.mark.parametrize("overlap", [1, 2])
def test_work_that_came_back_is_before_any_order(people, images, overlap) -> None:
    lead, ann, _ = people
    lead.patch(f"{images}/settings", json={"workflow": {"overlap": overlap, "review": "all"}})
    if overlap == 1:
        _submit(ann, images, "i3.png")
    else:
        _submit_pass(ann, images, "i3.png")
        _submit_pass(lead, images, "i3.png")
    sent = ann.reviewer.post(
        f"{images}/images/i3.png/review", json={"decision": "reject", "comment": "Tighter"}
    )
    assert sent.status_code == 200, sent.text
    orders = ["default", "least_confident", "margin", "no_predictions_above"]
    assert {_next(ann, images, order) for order in orders} == {"i3.png"}


def test_the_frames_of_a_video_are_in_no_queue(people, monkeypatch) -> None:
    """A video is worked on as a whole: its frames were counted, and handed out one by one as images."""
    lead, ann, org = people
    name = "Frames" + uuid.uuid4().hex[:8]
    body = {"name": name, "setup_type": "Video Detection", "classes": ["car"], "org": org}
    assert lead.post("projects", json=body).status_code == 201
    assert lead.patch(f"projects/{name}/settings", json={"workflow": {"review": "all"}}).status_code == 200
    repo = ProjectRepository.open(project_root(name))
    video = repo.videos.add(VideoRecord(0, str(repo.videos_dir / "a.mp4"), "a.mp4", 1.0, 10.0, 10, 48, 40))
    assert video is not None
    given, submitted, _ = (repo.videos.frame_image_id(video, number) for number in range(3))
    with transaction() as conn:
        conn.execute(update(image).where(image.c.id == submitted).values(stage="submitted"))
        me = get_user_by_username("oqann").id
        task = {"project_id": repo.project_id, "image_id": given, "assignee_id": me, "kind": "annotate"}
        conn.execute(insert(review_assignment).values(task))

    sdk = Client("http://testserver", api_key="unused")
    monkeypatch.setattr(sdk, "_http", TestClient(ann.app, headers=ann.headers))
    for kind in ("annotate", "review"):
        told = ann.get(f"projects/{name}/queue", params={"kind": kind}).json()
        assert (told["remaining"], told["assigned"]) == (0, 0)
        assert ann.post(f"projects/{name}/queue/next", params={"kind": kind}).json()["image"] is None
        assert sdk.project(name).queue(kind).remaining == 0
        assert sdk.project(name).next_task(kind).image is None
        arguments = {"project": name, "kind": kind}
        said = ann.post("agent/tools/next_task", json={"arguments": arguments}).json()
        assert not said["isError"] and said["structuredContent"]["image"] is None
