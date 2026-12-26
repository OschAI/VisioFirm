"""Both ways to ask for a deletion do the same: what is decided, logged, put on record for an undo, and approved."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

import visiofirm
from visiofirm import events
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.config import get_settings
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import agent_session, annotation_save, image, prediction_decision

CAR = {"label": "car", "bbox": [1, 1, 5, 5]}
WAYS = ("DELETE", "POST")


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    init_db()
    create_user("One", "Way", "oneway", "one@way.test", "pw-long-enough", "acme")
    found = get_user_by_username("oneway")
    assert found is not None
    headers = {"Authorization": f"Bearer {generate_api_key(found.id)}"}
    with TestClient(visiofirm.create_app(), headers=headers) as client:
        client.base_url = f"{client.base_url}/api/v1"
        yield client


@pytest.fixture
def repo(client: TestClient) -> ProjectRepository:
    """Two approved images, each with a car and another suggested."""
    name = f"OneWay{uuid.uuid4().hex[:8]}"
    made = client.post("/projects", json={"name": name, "setup_type": "Bounding Box", "classes": ["car"]})
    assert made.status_code == 201, made.text
    repo = ProjectRepository.open(get_settings().projects_dir / name)
    names = ["a.png", "b.png"]
    repo.images.add([(repo.images.path(one), 64, 48) for one in names])
    body = {
        "annotations": dict.fromkeys(names, [CAR]),
        "predictions": dict.fromkeys(names, [CAR | {"confidence": 0.4}]),
    }
    assert client.post(f"/projects/{name}/annotations/batch", json=body).status_code == 200
    return repo


def _session() -> str:
    session_id = uuid.uuid4().hex
    owner = get_user_by_username("oneway")
    assert owner is not None
    with transaction() as conn:
        conn.execute(insert(agent_session).values(id=session_id, user_id=owner.id, channel="mcp"))
    return session_id


def _delete(client: TestClient, repo: ProjectRepository, way: str, session: str = "") -> int:
    """All that is on the first image."""
    headers = {"X-VisioFirm-Agent-Session": session} if session else {}
    at = f"/projects/{repo.folder}/annotations"
    if way == "DELETE":
        answer = client.delete(at, params={"image": "a.png"}, headers=headers)
        assert answer.json() == {"deleted": 2, "dry_run": False, "would_delete": None}, answer.text
        return 2
    answer = client.post(f"{at}/delete", json={"images": ["a.png"]}, headers=headers)
    assert answer.status_code == 200, answer.text
    return int(answer.json()["changed"])


def _stored(repo: ProjectRepository) -> list[object]:
    images = select(image.c.reviewed_at.is_not(None), image.c.stage).where(
        image.c.project_id == repo.project_id
    )
    said = select(
        prediction_decision.c.label, prediction_decision.c.confidence, prediction_decision.c.accepted
    ).where(prediction_decision.c.project_id == repo.project_id)
    logged = (
        select(annotation_save.c.action, annotation_save.c.objects)
        .join(image, image.c.id == annotation_save.c.image_id)
        .where(image.c.project_id == repo.project_id)
        .order_by(annotation_save.c.id)
    )
    with connection() as conn:
        states = [tuple(row) for row in conn.execute(images.order_by(image.c.id))]
        return [states, [tuple(r) for r in conn.execute(said)], [tuple(r) for r in conn.execute(logged)]]


@pytest.mark.parametrize("way", WAYS)
def test_what_a_deletion_leaves(client: TestClient, repo: ProjectRepository, way: str) -> None:
    assert _delete(client, repo, way) == 2
    images, decisions, saves = _stored(repo)
    assert decisions == [("car", 0.4, False)]
    assert images == [(True, "done")] * 2
    assert saves == [("approved", 1), ("approved", 1), ("edited", 0)]


@pytest.mark.parametrize("way", WAYS)
def test_an_agents_deletion_is_undone(client: TestClient, repo: ProjectRepository, way: str) -> None:
    first = repo.images.all()[0].image_id

    def there() -> list[tuple[str, float | None]]:
        return [(a.label, a.confidence) for a in repo.annotations.of_image(first)]

    before, session = there(), _session()
    _delete(client, repo, way, session)
    assert there() == []
    undone = client.post(f"/projects/{repo.folder}/agent-sessions/{session}/undo", json={})
    assert undone.status_code == 200, undone.text
    assert there() == before


def test_the_event_says_what_was_asked_for(client: TestClient, repo: ProjectRepository) -> None:
    told: list[events.Event] = []
    listen = told.append
    events.subscribe("annotations.*", listen)
    try:
        _delete(client, repo, "DELETE")
    finally:
        events.unsubscribe(listen)
    assert [(e.action, e.target, e.details) for e in told] == [
        ("annotations.deleted", "a.png", {"predictions": None})
    ]


def test_a_rehearsal_deletes_nothing(client: TestClient, repo: ProjectRepository) -> None:
    at = f"/projects/{repo.folder}/annotations"
    answer = client.delete(at, params={"predictions": False, "dry_run": True}).json()
    assert answer == {"deleted": 0, "dry_run": True, "would_delete": 2}
    assert len(repo.annotations.matching()) == 4
