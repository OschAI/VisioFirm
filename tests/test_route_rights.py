"""Every route asks for the right that ``tests/route_rights.py`` lists it under, and lets nobody else in."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, insert

import visiofirm
from tests.app_routes import routes_of
from tests.route_rights import ALLOWED, CALLERS, TOKENS, right_of
from tests.webhooking import png
from visiofirm.accounts import administrators, sessions, tokens
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, get_user_by_username, init_db
from visiofirm.agent import chat, providers
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db.engine import transaction
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import passkey
from visiofirm.domain import SetupType
from visiofirm.plugins import registry
from visiofirm.schemas.labels import TemplateCreate
from visiofirm.schemas.webhooks import WebhookCreate
from visiofirm.services import templates
from visiofirm.services.uploads import UploadArea
from visiofirm.services.webhooks import endpoints

pytestmark = pytest.mark.slow
ROUTES = right_of()

# A refusal that does not say that there is something to refuse.
HIDDEN = {
    "Agent session not found",
    "File not found",
    "Job not found",
    "No such LLM endpoint",
    "No such passkey",
    "No such session",
    "No such token",
    "Workspace not found",
    "Project not found",
    "Template not found",
    "Upload not found",
    "Webhook not found",
}
# Whoever has the right is told this much: these requests come from another machine.
FROM_AFAR = "This changes files on the machine VisioFirm runs on"

IMAGE = "im0.png"  # every project here has it, but where a model would run on it
WITHOUT_IMAGE = {"box3d", "depth", "detect", "index", "ocr", "pointcloud", "prepare", "search", "segment"}
PICTURE = ("a.png", b"x", "image/png")
BOX = {"type": "count", "task": "boxes"}


@dataclass(frozen=True, slots=True)
class Sent:
    """What a request needs so that its route gets as far as the caller, where ``{}`` does not."""

    json: Mapping[str, object] = field(default_factory=dict)
    data: Mapping[str, str] | None = None
    file: str = ""  # the field that takes one
    query: str = ""


NEEDS = {
    "GET /api/v1/deliveries": Sent(query="?project={name}"),
    "GET /api/v1/webhooks": Sent(query="?project={name}"),
    "PATCH /api/v1/me/passkeys/{passkey_id}": Sent({"name": "Another"}),
    "POST /api/v1/agent/sessions": Sent({"project": "{name}"}),
    "POST /api/v1/agent/sessions/{session_id}/approvals": Sent({"tool_call_id": "none", "approve": False}),
    "POST /api/v1/agent/sessions/{session_id}/messages": Sent({"text": "Hello"}),
    "POST /api/v1/orgs": Sent({"name": "{new}"}),
    "POST /api/v1/orgs/{slug}/invitations": Sent({"role": "viewer"}),
    "POST /api/v1/projects": Sent({"name": "{new}", "setup_type": "Bounding Box", "classes": ["car"]}),
    "POST /api/v1/projects/{name}/annotations/batch": Sent({"annotations": {IMAGE: []}}),
    "POST /api/v1/projects/{name}/versions/commits": Sent({"message": "One"}),
    "POST /api/v1/projects/{name}/assignments": Sent({"images": [IMAGE]}),
    "POST /api/v1/projects/{name}/classes/delete": Sent({"name": "car"}),
    "POST /api/v1/projects/{name}/classes/rename": Sent({"name": "car", "new_name": "van"}),
    "POST /api/v1/projects/{name}/classes/merge": Sent({"sources": ["car"], "target": "van"}),
    "POST /api/v1/projects/{name}/classes/requests": Sent({"action": "add", "classes": ["bus"]}),
    "POST /api/v1/projects/{name}/classes/{class_name}/rename": Sent({"new_name": "van"}),
    "POST /api/v1/projects/{name}/columns": Sent({"name": "Cars", "source": BOX}),
    "POST /api/v1/projects/{name}/images/{filename}/review": Sent({"decision": "accept"}),
    "POST /api/v1/projects/{name}/tasks": Sent({"key": "more", "type": "box"}),
    "POST /api/v1/projects/{name}/transfer": Sent({"user": "rights-owner"}),
    "POST /api/v1/templates": Sent({"name": "{new}", "project": "{name}"}),
    "POST /api/v1/uploads/{upload_id}/batch": Sent(file="files"),
    "POST /api/v1/webhooks": Sent({"url": "http://127.0.0.1:9/hook", "project": "{name}"}),
    "PUT /api/v1/orgs/{slug}/logo": Sent(file="file"),
    "PUT /api/v1/orgs/{slug}/members": Sent({"username": "nobody-has-it"}),
    "PUT /api/v1/projects/{name}/classes": Sent({"classes": ["car"]}),
    "PUT /api/v1/projects/{name}/guide": Sent({"guide": "Draw tight boxes."}),
    "PUT /api/v1/projects/{name}/schema": Sent({"document": {"tasks": []}}),
    "PUT /api/v1/projects/{name}/visibility": Sent({"visibility": "organisation"}),
    "POST /api/v1/uploads/{upload_id}/files": Sent(
        data={"file_id": "a", "filename": "a.png", "total_chunks": "1"}
    ),
    "PUT /api/v1/uploads/{upload_id}/chunks": Sent(data={"file_id": "a", "chunk_index": "0"}, file="chunk"),
}


@dataclass(frozen=True, slots=True)
class Site:
    client: TestClient
    app: FastAPI
    ids: dict[str, int]
    org_id: int
    slug: str
    bearer: dict[str, str]

    # ------------------------------------------------------------ who asks
    def _cookie(self, person: str) -> str:
        """A session of its own for each request: some of them end the others."""
        response = Response()
        asked = Request({"type": "http", "method": "GET", "path": "/", "headers": [], "client": None})
        sessions.start(response, asked, self.ids[person], "password")
        return response.headers["set-cookie"].partition(";")[0]

    def headers(self, caller: str) -> dict[str, str]:
        if caller == "nobody":
            return {}
        if caller in TOKENS:
            return {"Authorization": f"Bearer {self.bearer[caller]}"}
        return {"Cookie": self._cookie(caller)}

    # ------------------------------------------------------------ for what
    def project(self, *, picture: bool) -> str:
        """One of the organisation's, with a class and perhaps an image."""
        root = project_root(f"Rights-{uuid.uuid4().hex[:12]}")
        repo = ProjectRepository.create(
            root, name=root.name, setup_type=SetupType.BOUNDING_BOX, org_id=self.org_id
        )
        repo.classes.add(["car"])
        if picture:
            repo.images_dir.mkdir()
            (repo.images_dir / IMAGE).write_bytes(png())
            repo.images.add([(str(repo.images_dir / IMAGE), 32, 32)])
        return root.name

    def _job(self, folder: str) -> str:
        with acting_as(Actor(user_id=self.ids["owner"])):
            return self.app.state.jobs.submit("nothing", folder, lambda handle: {}, project=folder).id

    def _template(self, folder: str) -> str:
        source = ProjectRepository.open(project_root(folder))
        body = TemplateCreate(name=folder, project=folder)
        return templates.create_template(body, user_id=self.ids["owner"], source_repo=source).key

    def _webhook(self, folder: str) -> int:
        project_id = ProjectRepository.open(project_root(folder)).project_id
        body = WebhookCreate(url="http://127.0.0.1:9/hook")
        return endpoints.create_webhook(body, org_id=self.org_id, project_id=project_id).id

    def _passkey(self) -> int:
        mine = {"user_id": self.ids["owner"], "credential_id": uuid.uuid4().hex, "public_key": b"x"}
        with transaction() as conn:
            return conn.execute(insert(passkey).values(**mine).returning(passkey.c.id)).scalar_one()

    def _session(self, folder: str, path: str) -> object:
        owner = self.ids["owner"]
        if "/agent/" in path:
            return chat.create_session(owner, project=folder)["id"]
        self._cookie("owner")
        return max(found.id for found in sessions.of_user(owner))

    def subjects(self, path: str) -> dict[str, object]:
        """What to put for the names in a path: the owner's, and all new, as the last test's may be gone."""
        last = path.rpartition("/")[2]
        folder = self.project(picture=last not in WITHOUT_IMAGE)
        makes: dict[str, Callable[[], object]] = {
            "{job_id}": lambda: self._job(folder),
            "{key}": lambda: self._template(folder) if "/templates/" in path else "boxes",
            "{passkey_id}": self._passkey,
            "{provider_id}": lambda: provider_of(self.ids["owner"]),
            "{session_id}": lambda: self._session(folder, path),
            "{token_id}": lambda: tokens.create(self.ids["owner"], "another")[1].id,
            "{upload_id}": lambda: UploadArea.create(self.ids["owner"]).upload_id,
            "{webhook_id}": lambda: self._webhook(folder),
        }
        return {
            "{name}": folder,
            "{project_name}": folder,
            "{slug}": self.slug,
            "{section}": "overview",
            "{class_name}": "car",
            "{filename}": IMAGE,
            "{filename:path}": f"{folder}/images/{IMAGE}",
            **{name: make() for name, make in makes.items() if name in path},
        }

    # ------------------------------------------------------------ asking
    def ask(
        self,
        caller: str,
        route: str,
        subjects: Mapping[str, object],
        headers: Mapping[str, str] | None = None,
    ) -> Response:
        method, _, path = route.partition(" ")
        sent = NEEDS.get(route, Sent())
        body: dict[str, object] = {}
        if sent.file or sent.data:
            data = json.loads(_filled(json.dumps(sent.data), subjects))
            body = {"data": data, "files": {sent.file: PICTURE} if sent.file else None}
        elif sent.json or method not in ("GET", "DELETE"):
            body = {"json": json.loads(_filled(json.dumps(sent.json), subjects))}
        self.client.cookies.clear()
        place = _filled(path + sent.query, subjects)
        return self.client.request(
            method, place, headers=headers or self.headers(caller), follow_redirects=False, **body
        )


def provider_of(user_id: int) -> int:
    """A model of this person's that never answers."""
    nowhere = "http://model.invalid/v1"
    return providers.create(user_id, name="Mine", base_url=nowhere, model="none", api_key=None, vision=False)


def _filled(text: str, subjects: Mapping[str, object]) -> str:
    for name, value in {"{new}": f"New-{uuid.uuid4().hex[:8]}", **subjects}.items():
        text = text.replace(name, str(value))
    head, brace, rest = text.partition("/{")
    while brace:  # the rest are numbers and names of things that are not there
        text = f"{head}/0{rest.partition('}')[2]}"
        head, brace, rest = text.partition("/{")
    return text


@pytest.fixture(scope="module")
def site() -> Iterator[Site]:
    """The same people in every module that asks for it, with an organisation of their own in each."""
    once = uuid.uuid4().hex[:8]
    init_db()
    ids = {}
    for name in ("admin", "stranger", "viewer", "editor", "owner"):
        create_user(name.title(), "Rights", f"rights-{name}", f"{name}@rights.test", "pw-long-enough", "acme")
        found = get_user_by_username(f"rights-{name}")
        assert found is not None
        ids[name] = found.id
        provider_of(found.id)  # without one a conversation asks for it first
    store = get_organisation_store()
    org = store.create_organisation(f"Rights Lab {once}", owner_id=ids["owner"])
    store.add_member(org.org_id, ids["editor"], Role.EDITOR)
    store.add_member(org.org_id, ids["viewer"], Role.VIEWER)
    own = store.personal_organisation(ids["owner"], "rights-owner")
    kept = project_root(f"Rights-elsewhere-{once}")
    ProjectRepository.create(kept, name=kept.name, setup_type=SetupType.BOUNDING_BOX, org_id=own.org_id)
    bearer = {
        "reading": tokens.create(ids["owner"], "reading", scopes=["read"])[0],
        "annotating": tokens.create(ids["owner"], "annotating", scopes=["read", "write"])[0],
        "elsewhere": tokens.create(ids["owner"], "elsewhere", projects=[kept.name])[0],
    }
    before = administrators.admins()
    app = visiofirm.create_app()
    # From another machine: from this one, some routes set up the assistants that are installed here.
    with TestClient(app, client=("198.51.100.7", 4711), raise_server_exceptions=False) as client:
        administrators.set_admins([ids["admin"]])
        yield Site(client, app, ids, org.org_id, org.slug, bearer)
        administrators.set_admins(before)
        # Invited by a test: in the next module the stranger is one again.
        if store.role_in(org.org_id, ids["stranger"]):
            store.remove_member(org.org_id, ids["stranger"])


@pytest.fixture()
def on_the_loop() -> Iterator[list[str]]:
    """The statements sent from the thread that answers everybody, which waits as long as the database does."""
    seen: list[str] = []

    def note(conn: object, cursor: object, statement: str, *_: object) -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:  # a thread of its own
            return
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    yield seen
    event.remove(Engine, "before_cursor_execute", note)


def _refused(answer: Response) -> bool:
    if answer.status_code in (302, 303, 307):
        return answer.headers["location"].startswith("/auth/login?next=")
    if answer.status_code not in (401, 403, 404):
        return False
    told = answer.json()["detail"] if "json" in answer.headers["content-type"] else ""
    if told.startswith(FROM_AFAR):
        return False
    return answer.status_code != 404 or told in HIDDEN


def test_every_route_is_listed_under_a_right() -> None:
    app = visiofirm.create_app()
    if registry.routers:
        pytest.skip("a plugin adds routes of its own")
    assert {route.named for route in routes_of(app)} == ROUTES.keys()


@pytest.mark.parametrize("route", ROUTES)
def test_a_route_lets_in_whom_its_right_does(site: Site, route: str, on_the_loop: list[str]) -> None:
    method, _, path = route.partition(" ")
    allowed = ALLOWED[ROUTES[route]]
    subjects = site.subjects(path)
    answers = {}
    for caller in sorted(CALLERS, key=allowed.__contains__):  # who has the right may change what it is about
        answers[caller] = site.ask(caller, route, subjects)
        if caller in allowed and method == "DELETE":
            subjects = site.subjects(path)
    told = {caller: f"{answer.status_code} {answer.text[:160]}" for caller, answer in answers.items()}
    wrong = {caller for caller, answer in answers.items() if _refused(answer) == (caller in allowed)}
    assert not wrong, f"not as '{ROUTES[route]}' says: { {caller: told[caller] for caller in wrong} }"
    without_zone = {
        caller: found for caller, answer in answers.items() if (found := NO_ZONE.findall(answer.text))
    }
    assert not without_zone, "the page would take these times for the reader's own"
    failed = {caller for caller, answer in answers.items() if answer.status_code >= 500}
    assert not failed or route in FAILS, {caller: told[caller] for caller in failed}
    assert not on_the_loop, "everybody else waits for these"


# A time in an answer that ends at the quote, with neither Z nor an offset.
NO_ZONE = re.compile(r'"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::[\d.]+)?"')

FAILS = {
    "GET /api/v1/agent/providers/{provider_id}/models",  # there is no model behind the address
}


# ------------------------------------------------------------ the same twice at the same moment
DRAWN = {"label": "car", "bbox": [1, 1, 9, 9]}
NAMES = ("first_name", "last_name", "username", "password")
# What gets as far as storing something, where the request above does not.
STORES = NEEDS | {
    "PATCH /api/v1/me/preferences": Sent({"theme": "dark"}),
    "PATCH /api/v1/projects/{name}/items/{item_id}/meta": Sent({"meta": {"place": "here"}}),
    "PATCH /api/v1/projects/{name}/settings": Sent({"description": "Cars"}),
    "POST /api/v1/agent/providers": Sent(
        {"name": "Mine", "base_url": "http://model.invalid/v1", "model": "none"}
    ),
    "POST /api/v1/me/tokens": Sent({"name": "One"}),
    "POST /api/v1/projects/{name}/annotations/batch": Sent({"annotations": {IMAGE: [DRAWN]}}),
    "POST /api/v1/projects/{name}/classes": Sent({"classes": ["bus"]}),
    "POST /api/v1/projects/{name}/columns": Sent(
        {"name": "Cars", "source": {"type": "count", "task": "box"}}
    ),
    "POST /api/v1/projects/{name}/images": Sent(file="files"),
    "POST /api/v1/projects/{name}/images/{filename}/comments": Sent({"body": "Which one?"}),
    "POST /api/v1/projects/{name}/images/{filename}/flags": Sent({"reason": "Which one?"}),
    "POST /api/v1/projects/{name}/images/{filename}/sets": Sent({"start": "blank"}),
    "POST /api/v1/projects/{name}/images/{filename}/time": Sent({"seconds": 5}),
    "POST /api/v1/projects/{name}/items/meta": Sent({"items": {IMAGE: {"place": "here"}}}),
    "POST /api/v1/projects/{name}/versions/commits": Sent({"message": "One", "allow_empty": True}),
    "POST /api/v1/projects/{name}/versions/tags": Sent({"name": "one"}),
    "POST /auth/register": Sent(data=dict.fromkeys(NAMES, "{new}") | {"email": "{new}@twice.test"}),
    "PUT /api/v1/admin/settings/agents": Sent({"enabled": True}),
    "PUT /api/v1/admin/signup": Sent({"mode": "open"}),
    "PUT /api/v1/me/shortcuts": Sent({"shortcuts": {}}),
    "PUT /api/v1/orgs/{slug}/members": Sent({"username": "rights-stranger", "role": "viewer"}),
    "PUT /api/v1/projects/{name}/images/{filename}/annotations": Sent({"annotations": [DRAWN]}),
    "PUT /api/v1/projects/{name}/images/{filename}/predictions": Sent(
        {"predictions": [{**DRAWN, "confidence": 0.5}]}
    ),
    "PUT /api/v1/projects/{name}/items/{item_id}/response": Sent({"values": {}}),
}


# What both are told, where the second is not simply refused.
SETTLED = {
    "POST /api/v1/me/2fa/enrol": {200},
    "POST /api/v1/me/sessions/revoke-others": {200},
    "POST /api/v1/projects": {201, 409},
    "POST /api/v1/templates": {201},
    "POST /auth/register": {303},
    "PUT /api/v1/admin/incidents/settings": {200},
    "PUT /api/v1/admin/settings/agents": {200},
    "PUT /api/v1/admin/signup": {200},
    "PUT /api/v1/projects/{name}/grid-view": {200},
}


@pytest.fixture()
def side_by_side() -> Iterator[None]:
    """Each thread waits before its first insert until another comes as far, and not for long."""
    both = threading.Barrier(2, timeout=0.4)
    seen: set[threading.Thread] = set()

    def wait(conn: object, cursor: object, statement: str, *_: object) -> None:
        if statement.startswith("INSERT") and threading.current_thread() not in seen:
            seen.add(threading.current_thread())
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait()

    event.listen(Engine, "before_cursor_execute", wait)
    yield
    event.remove(Engine, "before_cursor_execute", wait)


@pytest.mark.parametrize("route", [r for r in ROUTES if not r.startswith("GET ") and r not in FAILS])
def test_the_same_twice_at_once_is_no_unexpected_error(
    site: Site, route: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Both look whether it is there, both find nothing, and the database refuses the second."""
    if route in STORES:
        monkeypatch.setitem(NEEDS, route, STORES[route])
    subjects = site.subjects(route.partition(" ")[2]) | {"{new}": f"twice-{uuid.uuid4().hex[:8]}"}
    for image in ProjectRepository.open(project_root(str(subjects["{name}"]))).images.all():
        subjects["{item_id}"] = image.image_id
    caller = "admin" if ROUTES[route] == "administers the server" else "owner"
    headers = site.headers(caller)
    request.getfixturevalue("side_by_side")
    with ThreadPoolExecutor(2) as pool:
        asked = [pool.submit(site.ask, caller, route, subjects, headers) for _ in range(2)]
        answers = [done.result() for done in asked]
    told = [f"{answer.status_code} {answer.text[:200]}" for answer in answers]
    found = {answer.status_code for answer in answers}
    assert max(found) < 500, told
    assert found == SETTLED.get(route, found), told


# ------------------------------------------------------------ numbers that no database keeps


def _numbers(site: Site, route: str) -> dict[str, list[str]]:
    """The whole numbers a request takes, by where they stand: ``path``, ``query`` and ``body``."""
    method, _, path = route.partition(" ")
    document = site.app.openapi()
    asked = document["paths"].get(path, {}).get(method.lower(), {})
    found: dict[str, list[str]] = {"path": [], "query": [], "body": []}
    for one in asked.get("parameters", []):
        if '"integer"' in json.dumps(one["schema"]):
            found[one["in"]].append(one["name"])
    content = asked.get("requestBody", {}).get("content", {}).get("application/json", {})
    named = content.get("schema", {}).get("$ref", "").rpartition("/")[2]
    fields = document["components"]["schemas"].get(named, {}).get("properties", {})
    found["body"] = [name for name, schema in fields.items() if '"integer"' in json.dumps(schema)]
    return found


@pytest.mark.parametrize("huge", [2**31, 10**23])  # more than PostgreSQL's integer, and than SQLite's
@pytest.mark.parametrize("route", [route for route in ROUTES if route not in FAILS])
def test_a_number_too_large_to_keep_is_no_unexpected_error(
    site: Site, route: str, huge: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In an address it names nothing; anywhere else it is refused."""
    sent = STORES.get(route, Sent())
    path = route.partition(" ")[2]
    caller = "admin" if ROUTES[route] == "administers the server" else "owner"
    numbers = _numbers(site, route)
    told = {}
    for name in numbers["path"]:
        monkeypatch.setitem(NEEDS, route, sent)
        answer = site.ask(caller, route, site.subjects(path) | {f"{{{name}}}": huge})
        if "Field required" not in answer.text:  # the body is looked at before
            told[name] = f"{answer.status_code} {answer.text[:200]}"
    assert all(answer.startswith("404") for answer in told.values()), told
    for name in numbers["query"]:
        more = f"{sent.query}&{name}={huge}" if sent.query else f"?{name}={huge}"
        monkeypatch.setitem(NEEDS, route, Sent(sent.json, query=more))
        answer = site.ask(caller, route, site.subjects(path))
        told[name] = f"{answer.status_code} {answer.text[:200]}"
    for name in numbers["body"]:
        for value in (huge, [huge]):
            monkeypatch.setitem(NEEDS, route, Sent({**sent.json, name: value}))
            answer = site.ask(caller, route, site.subjects(path))
            told[f"{name}={value}"] = f"{answer.status_code} {answer.text[:200]}"
    assert not [answer for answer in told.values() if answer.startswith("5")], told


def test_a_number_too_large_is_told_by_where_it_stands(site: Site) -> None:
    headers = site.headers("owner")
    place = f"/api/v1/projects/{site.project(picture=True)}"
    for number in ("99999999999999999999999", "99999999999999999999999.0"):
        nothing = site.client.delete(f"{place}/comments/{number}", headers=headers)
        assert (nothing.status_code, nothing.json()["error"]) == (404, "not_found")
    body = {"body": "Which one?", "parent_id": 10**23}
    refused = site.client.post(f"{place}/images/{IMAGE}/comments", json=body, headers=headers)
    assert (refused.status_code, refused.json()["error"]) == (422, "invalid_request")
    assert "incident" not in refused.json()
