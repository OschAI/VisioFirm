"""A browser takes ``..`` and ``.`` out of an address before it asks: what is left must not be another deed.

``DELETE /projects/Cars/classes/..?dry_run=true`` arrives as ``DELETE /projects/Cars/?dry_run=true``. That was
answered with a redirect to ``/projects/Cars``, and the project was deleted by a question.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

import fastapi.routing
import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.testclient import TestClient

import visiofirm
from tests.app_routes import routes_of
from tests.test_route_rights import NEEDS, Sent
from tests.webhooking import png
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.core.filenames import safe_filename
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import ValidationFailed

HOME = "Folded"
API = f"/api/v1/projects/{HOME}"
PLACE = re.compile(r"{[^}]+}")
# No image and no project is called so (the test below), and the request says nothing that tells the one deed
# from the other: a client that sends such a name anyway has to stop at its own side.
NO_SUCH_NAME = {
    ("POST /api/v1/projects/{name}/images/{filename}/depth", "estimate_all"),
    ("POST /api/v1/projects/{name}/images/archive", "archive_project"),
    ("DELETE /api/v1/projects/{name}/images", "delete_project"),
    ("DELETE /api/v1/projects/{name}/annotations", "delete_project"),
    ("DELETE /api/v1/projects/{name}/predictions", "delete_project"),
}


class Reached(Exception):
    """A route that changes something was about to run."""


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    """The owner of a project that has one image and one class."""
    init_db()
    app = visiofirm.create_app()
    with TestClient(app, raise_server_exceptions=False) as found:
        create_user("Folded", "Owner", "foldedowner", "folded@owner.test", "pw-long-enough", "acme")
        found.post("/auth/login", data={"identifier": "foldedowner", "password": "pw-long-enough"})
        owner = get_user_by_username("foldedowner")
        assert owner is not None
        org = get_organisation_store().personal_organisation(owner.id, owner.username)
        repo = ProjectRepository.create(
            project_root(HOME), name=HOME, setup_type=SetupType.BOUNDING_BOX, org_id=org.org_id
        )
        repo.classes.add(["car"])
        repo.images_dir.mkdir()
        (repo.images_dir / "a.png").write_bytes(png())
        repo.images.add([(str(repo.images_dir / "a.png"), 32, 32)])
        yield found


@pytest.fixture
def reached(monkeypatch) -> list[str]:
    """What would have run, by the name of its function; nothing that changes something does."""
    names: list[str] = []
    run = fastapi.routing.run_endpoint_function
    changes = {route.endpoint for route in routes_of(visiofirm.create_app()) if route.method != "GET"}

    async def record(*, dependant: Dependant, values: dict[str, object], is_coroutine: bool) -> object:
        called = dependant.call
        assert called is not None
        if f"{called.__module__}.{called.__qualname__}" not in changes:
            return await run(dependant=dependant, values=values, is_coroutine=is_coroutine)
        names.append(called.__name__)
        raise Reached

    monkeypatch.setattr(fastapi.routing, "run_endpoint_function", record)
    return names


def folded(path: str) -> str:
    """The path that a browser sends for this one (https://url.spec.whatwg.org/#path-state)."""
    kept: list[str] = []
    parts = path.split("/")[1:]
    for part in parts:
        plain = part.lower().replace("%2e", ".")
        if plain == ".." and kept:
            kept.pop()
        if plain not in (".", ".."):
            kept.append(part)
        elif part is parts[-1]:
            kept.append("")
    return "/" + "/".join(kept)


def test_folding_is_what_a_browser_does():
    assert folded("/a/b/..") == folded("/a/b/%2E%2e") == "/a/"
    assert folded("/a/./b") == folded("/a/%2e/b") == folded("/a/c/../b") == "/a/b"
    assert folded("/a/b/.") == folded("/a/b/") == "/a/b/"


# ------------------------------------------------------------- the deletion
@pytest.mark.parametrize("name", ["..", "%2e%2e"])
@pytest.mark.parametrize("query", ["", "?dry_run=true", "?delete_annotations=true"])
def test_deleting_a_class_called_dots_never_deletes_the_project(client, reached, name, query):
    answer = client.delete(folded(f"{API}/classes/{name}") + query)
    assert reached == []
    assert answer.status_code == 404
    assert "slash" in answer.json()["detail"]


def test_a_trailing_slash_is_followed_only_to_look(client, reached):
    assert client.get(f"{API}/").json()["name"] == HOME
    assert client.head(f"{API}/", follow_redirects=False).status_code == 307
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert client.request(method, f"{API}/classes/", json={}).status_code in (404, 405), method
    assert client.post("/dashboard").status_code in (404, 405)
    assert client.delete("/api/v1/nothing/here/").status_code == 404
    assert reached == []


def test_a_deletion_refuses_what_it_does_not_know(client, reached):
    answer = client.delete(f"{API}?dry_run=true")
    assert (answer.status_code, reached) == (422, [])
    assert "dry_run" in answer.json()["detail"]
    client.delete(API)
    assert reached == ["delete_project"]


def test_the_refusal_comes_before_anything_is_read(client):
    with TestClient(client.app) as nobody:
        assert nobody.delete("/api/v1/projects/NoSuchProject?dry_run=true").status_code == 422


# ---------------------------------------------------------- every route
def _paths(app: FastAPI) -> list[tuple[str, str]]:
    return [(route.method, route.path) for route in routes_of(app) if route.method != "GET"]


def _filled(path: str, odd: int, value: str) -> str:
    places = [found.group() for found in PLACE.finditer(path)]
    values = [HOME if place in ("{name}", "{project_name}") else "1" for place in places]
    values[odd] = value
    put = iter(values)
    return PLACE.sub(lambda _: next(put), path)


def test_every_deletion_refuses_an_unknown_parameter(client, reached):
    deletions = [path for method, path in _paths(client.app) if method == "DELETE"]
    assert len(deletions) > 20
    for path in deletions:
        answer = client.delete(
            _filled(path, 0, HOME) if PLACE.search(path) else path, params={"unheard": "1"}
        )
        assert answer.status_code == 422, path
    assert reached == []


@pytest.mark.parametrize("value", ["..", ".", "%2e%2e", "%2E", ""])
def test_no_folded_address_does_another_deed(client, reached, value):
    ways = {route.named: route.endpoint.rpartition(".")[2] for route in routes_of(client.app)}
    others = []
    for method, path in _paths(client.app):
        for odd in range(len(PLACE.findall(path))):
            sent = NEEDS.get(f"{method} {path}", Sent())
            reached.clear()
            client.request(method, folded(_filled(path, odd, value)), json=dict(sent.json))
            route = f"{method} {path}"
            found = {name for name in reached if name != ways[route]}
            others += [(route, value, name) for name in found if (route, name) not in NO_SUCH_NAME]
    assert others == []


@pytest.mark.parametrize("name", [".", "..", "..."])
def test_no_image_and_no_project_is_called_dots(name):
    with pytest.raises(ValidationFailed):
        safe_filename(name)
    with pytest.raises(ValidationFailed):
        project_root(name)


def test_a_project_is_deleted_by_its_given_name_and_by_no_other_that_leads_to_it(client: TestClient) -> None:
    new = {"name": "Night 7", "setup_type": "Bounding Box", "classes": ["car"]}
    made = client.post("/api/v1/projects", json=new)
    assert made.status_code == 201 and made.json()["name"] == "Night 7", made.text
    for close in ("Night  7", "Night 7 ", "night 7", ".Night 7"):
        assert client.delete(f"/api/v1/projects/{close}").status_code in (400, 404), close
    assert client.delete("/api/v1/projects/Night 7").status_code == 204
    assert client.get("/api/v1/projects/Night 7").status_code == 404
