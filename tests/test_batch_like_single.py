"""Many images saved in one request end as each saved alone: their stages, tasks, history and events."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import visiofirm
from visiofirm import events
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.config import get_settings
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation_save, image, image_claim, review_assignment
from visiofirm.services import workflow

BOX = {"label": "car", "bbox": [4, 4, 20, 20]}
NAMES = [f"i{index}.png" for index in range(8)]
SETTINGS: dict[str, dict[str, object]] = {
    "off": {"review": "off"},
    "all": {"review": "all"},
    "own": {"review": "all", "self_review": True},
    "overlap": {"review": "all", "overlap": 2},
    "nobody": {"review": "all", "reject": "none", "self_review": True},
}


@dataclass(frozen=True, slots=True)
class Team:
    client: TestClient
    lead: dict[str, str]
    editor: dict[str, str]
    org: str


@pytest.fixture(scope="module")
def team() -> Iterator[Team]:
    init_db()
    keys = []
    names = [f"{who}{uuid.uuid4().hex[:6]}" for who in ("lead", "edit")]
    for name in names:
        create_user(name, "Batch", name, f"{name}@test.local", "pw-long-enough", "acme")
        found = get_user_by_username(name)
        assert found is not None
        keys.append({"Authorization": f"Bearer {generate_api_key(found.id)}"})
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = f"{client.base_url}/api/v1"
        org = client.post("/orgs", json={"name": f"Batch {names[0]}"}, headers=keys[0]).json()["slug"]
        member = {"username": names[1], "role": "editor"}
        assert client.put(f"/orgs/{org}/members", json=member, headers=keys[0]).status_code < 300
        yield Team(client, keys[0], keys[1], org)


def _project(team: Team, rules: dict[str, object]) -> ProjectRepository:
    """Two images each: new, begun by the editor, submitted by them, sent back or done."""
    name = f"Like{uuid.uuid4().hex[:8]}"
    body = {"name": name, "setup_type": "Bounding Box", "classes": ["car"], "org": team.org}
    assert team.client.post("/projects", json=body, headers=team.lead).status_code == 201
    repo = ProjectRepository.open(get_settings().projects_dir / name)
    repo.images.add([(repo.images.path(one), 64, 48) for one in NAMES])
    at = f"/projects/{name}"
    asked = team.client.patch(f"{at}/settings", json={"workflow": rules}, headers=team.lead)
    assert asked.status_code == 200, asked.text
    for index, one in enumerate(NAMES[2:]):
        draft = {"annotations": [BOX], "draft": index < 2}
        assert _put(team, repo, one, draft, team.editor) == 200
        team.client.post(f"{at}/images/{one}/claim", headers=team.editor)
    for one in NAMES[6:]:
        decided = {"decision": "reject", "comment": "again"}
        team.client.post(f"{at}/images/{one}/review", json=decided, headers=team.lead)
    return repo


def _put(team: Team, repo: ProjectRepository, name: str, body: object, who: dict[str, str]) -> int:
    at = f"/projects/{repo.folder}/images/{name}/annotations"
    return team.client.put(at, json=body, headers=who).status_code


def _stored(repo: ProjectRepository) -> list[list[tuple[object, ...]]]:
    names = select(image.c.id).where(image.c.project_id == repo.project_id).order_by(image.c.id)
    images = select(
        image.c.stage, image.c.submitted_by, image.c.reviewed_at.is_not(None), image.c.reviewed_by
    )
    tasks = select(*(review_assignment.c[key] for key in ("image_id", "assignee_id", "kind", "status")))
    saves = select(*(annotation_save.c[key] for key in ("image_id", "user_id", "action", "objects")))
    claims = select(image_claim.c.image_id, image_claim.c.user_id)
    with connection() as conn:
        ids = {image_id: place for place, image_id in enumerate(conn.execute(names).scalars())}
        found = [[tuple(row) for row in conn.execute(images.where(image.c.id.in_(ids)).order_by(image.c.id))]]
        for table, statement in ((review_assignment, tasks), (annotation_save, saves), (image_claim, claims)):
            of_these = conn.execute(statement.where(table.c.image_id.in_(ids)))
            found.append(sorted((ids[row[0]], *row[1:]) for row in of_these))
        return found


@pytest.mark.parametrize("who", ["lead", "editor"])
@pytest.mark.parametrize("draft", [False, True])
@pytest.mark.parametrize("rules", SETTINGS)
def test_a_batch_ends_as_each_image_saved_alone(team: Team, rules: str, draft: bool, who: str) -> None:
    alone, together = (_project(team, SETTINGS[rules]) for _ in range(2))
    if rules == "all":
        begun = [row[0] for row in _stored(together)[0]]
        assert begun == [s for s in ("new", "in_progress", "submitted", "rework") for _ in range(2)]
    headers = team.lead if who == "lead" else team.editor
    told: list[tuple[int | None, str, object, dict[str, object]]] = []

    def listen(event: events.Event) -> None:
        assert event.org_id is not None
        told.append((event.project_id, event.action, event.target, event.details))

    events.subscribe("*", listen)
    try:
        for name in NAMES:
            assert _put(team, alone, name, {"annotations": [BOX], "draft": draft}, headers) == 200
        body = {"annotations": {name: [BOX] for name in NAMES}, "draft": draft}
        at = f"/projects/{together.folder}/annotations/batch"
        answer = team.client.post(at, json=body, headers=headers)
    finally:
        events.unsubscribe(listen)
    assert answer.json() == {"images": 8, "annotations": 8, "predictions": 0}

    def said(repo: ProjectRepository) -> list[tuple[int, str, str]]:
        places = {str(record.image_id): place for place, record in enumerate(repo.images.all())}
        return sorted((places[str(t)], a, repr(d)) for i, a, t, d in told if i == repo.project_id)

    assert _stored(together) == _stored(alone)
    assert said(together) == said(alone)


def test_a_share_of_a_batch_waits_for_a_review(team: Team) -> None:
    """The same images as when each is saved alone: they are picked by their id."""
    repo = _project(team, {"review": "sample", "review_sample": 50})
    at = f"/projects/{repo.folder}/annotations/batch"
    repo.images.add([(repo.images.path(f"n{index}.png"), 64, 48) for index in range(20)])
    body = {"annotations": {f"n{index}.png": [BOX] for index in range(20)}}
    assert team.client.post(at, json=body, headers=team.editor).status_code == 200
    rules = workflow.settings(repo)
    images = {record.image_id for record in repo.images.all() if Path(record.path).name[0] == "n"}
    picked = {image_id for image_id in images if workflow._needs_review(image_id, rules)}
    assert 0 < len(picked) < 20
    stages = select(image.c.id).where(image.c.id.in_(images), image.c.stage == "submitted")
    with connection() as conn:
        assert set(conn.execute(stages).scalars()) == picked
    assert repo.images.reviewed_among(images) == images - picked
