"""Where a plugin protects main, what goes to a branch goes through, whichever way in: and nothing else does."""

from __future__ import annotations

import pytest

from tests import workflow_fixtures
from tests.workflow_fixtures import BOX, _ok, _save
from visiofirm.accounts.access import project_root
from visiofirm.db.repository import ProjectRepository
from visiofirm.plugins import Refused, registry
from visiofirm.services.versions import branches, committing, reading, refs

api = workflow_fixtures.api
project = workflow_fixtures.project

OTHER = {**BOX, "label": "dog"}
IMAGE = "i0.png"


@pytest.fixture
def protected(api, project, monkeypatch) -> ProjectRepository:
    """The project with one box on main, a branch "side", and nobody may change main."""
    client, keys, _ = api
    name, _ = project
    _save(client, name, IMAGE, keys["wfann"])
    repo = ProjectRepository.open(project_root(name))
    committing.commit(repo, "one")
    branches.create_branch(repo, "side")

    def main_is_protected(folder: str, user_id: int, write: bool, action: str | None) -> Refused | None:
        return Refused("main is protected") if write and action != "branch" else None

    monkeypatch.setattr(registry, "project_authorizers", [main_is_protected])
    monkeypatch.setattr(registry, "feature_check", lambda name: name == "branches")
    return repo


def _route(client, headers, address: str, body: dict[str, object]) -> bool:
    answer = client.post(address, json=body, headers=headers)
    assert answer.status_code in (200, 201, 403), answer.text
    return answer.status_code != 403


def _tool(client, headers, tool: str, arguments: dict[str, object]) -> bool:
    answer = _ok(client.post(f"agent/tools/{tool}", json={"arguments": arguments}, headers=headers))
    assert not answer["isError"] or "main is protected" in str(answer), answer
    return not answer["isError"]


def _labels(repo: ProjectRepository, ref: str | None = None) -> list[str]:
    [image_id] = [i.image_id for i in repo.images.all() if i.path.endswith(IMAGE)]
    held = reading.annotations_at(repo, image_id, ref) if ref else repo.annotations.of_image(image_id)
    return [a.label for a in held]


@pytest.mark.parametrize("ref", ["side", "main", None])
@pytest.mark.parametrize("way", ["route", "tool"])
def test_annotations_sent_to_a_branch(api, protected, way, ref) -> None:
    client, keys, _ = api
    body: dict[str, object] = {"annotations": {IMAGE: [OTHER]}, **({"ref": ref} if ref else {})}
    name, headers = protected.folder, keys["wfann"]
    if way == "route":
        through = _route(client, headers, f"projects/{name}/annotations/batch", body)
    else:
        through = _tool(client, headers, "save_annotations", {"project": name, "confirm": True, **body})
    assert through == (ref == "side")
    assert _labels(protected, "side") == (["dog"] if through else ["car"])
    assert _labels(protected) == ["car"]


@pytest.mark.parametrize("branch", ["side", "main", None])
@pytest.mark.parametrize("way", ["route", "tool"])
def test_a_commit_to_a_branch(api, protected, way, branch) -> None:
    client, keys, _ = api
    name, headers = protected.folder, keys["wfann"]
    before = {ref: refs.head(protected, ref) for ref in ("main", "side")}
    body = {"message": "two", "allow_empty": True, **({"branch": branch} if branch else {})}
    if way == "route":
        through = _route(client, headers, f"projects/{name}/versions/commits", body)
    else:
        through = _tool(client, headers, "commit", {"project": name, **body})
    assert through == (branch == "side")
    assert (refs.head(protected, "side") != before["side"]) == through
    assert refs.head(protected, "main") == before["main"]


def test_a_branch_named_where_nothing_reads_it_opens_nothing(api, protected) -> None:
    client, keys, _ = api
    address = f"projects/{protected.folder}"
    for path, body in (
        ("annotations/batch", {"annotations": {IMAGE: []}}),
        ("versions/commits", {"message": "two", "allow_empty": True}),
    ):
        for named in ("ref", "branch"):
            answer = client.post(f"{address}/{path}?{named}=side", json=body, headers=keys["wfann"])
            assert answer.status_code in (403, 422), answer.text
    assert _labels(protected) == ["car"]
