"""People to call the tools: an organisation's owner, editor and viewer, an outsider, an administrator.

And one administrator to talk with the assistant, over a scripted model.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fake_llm import FakeLLM
from fastapi.testclient import TestClient

from tests.assistant.people import URL, Person, new_person, png
from tests.webhooking import Receiver
from visiofirm.agent.chat import turn


@pytest.fixture(scope="module")
def prefix() -> str:
    """What the people's names begin with; a module that lists all they have takes one of its own."""
    return "walk"


@pytest.fixture(scope="module")
def people(prefix: str) -> Iterator[dict[str, Person]]:
    import visiofirm
    from visiofirm.accounts.administrators import admins, set_admins
    from visiofirm.accounts.user import get_user_by_username, init_db

    init_db()
    app = visiofirm.create_app()
    with TestClient(app, base_url=URL):
        roles = ("owner", "editor", "viewer", "outsider", "admin")
        found = {role: new_person(app, f"{prefix}{role}", f"Walk{role}") for role in roles}
        before = admins()
        set_admins([get_user_by_username(found["admin"].name).id])
        yield found
        set_admins(before)


@pytest.fixture(scope="module")
def org(people: dict[str, Person], prefix: str) -> str:
    owner, name = people["owner"], f"{prefix.title()}ers"
    known = [org["slug"] for org in owner.call("list_orgs")["orgs"] if org["name"] == name]
    if known:  # another module of tests made it
        return known[0]
    slug = owner.call("create_org", name=name)["slug"]
    for role in ("editor", "viewer"):
        owner.call("set_member", org=slug, member=people[role].name, role=role, confirm=True)
    return slug


@pytest.fixture(scope="module")
def username(request: pytest.FixtureRequest) -> str:
    """The talker's, each module its own."""
    return "chat" + request.module.__name__.rpartition("test_")[2].replace("_", "")


@pytest.fixture(scope="module")
def client(username: str) -> Iterator[TestClient]:
    import visiofirm
    from visiofirm.accounts.administrators import admins, set_admins
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Chat", "User", username, f"{username}@test.local", "pw", "acme")
    user_id = get_user_by_username(username).id
    # The fake LLM listens on localhost, which only an administrator may add.
    before = admins()
    set_admins([*before, user_id])
    key = generate_api_key(user_id)
    with TestClient(visiofirm.create_app(), base_url=URL) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        yield c
    set_admins(before)


@pytest.fixture(scope="module")
def user_id(client: TestClient) -> int:
    return client.get("/me").json()["id"]


@pytest.fixture
def browser(client: TestClient, username: str) -> Iterator[TestClient]:
    """The same account signed in with a browser session: what issuing credentials needs."""
    with TestClient(client.app) as c:
        c.post("/auth/login", data={"identifier": username, "password": "pw"}, follow_redirects=False)
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture(scope="module")
def project(client: TestClient, username: str) -> str:
    body = {"name": f"Play{username}", "setup_type": "Bounding Box", "classes": ["car", "person"]}
    name = client.post("/projects", json=body).json()["name"]
    files = [("files", (f"c{i}.png", png(i), "image/png")) for i in range(3)]
    client.post(f"/projects/{name}/images", files=files)
    return name


@pytest.fixture(scope="module")
def llm() -> Iterator[FakeLLM]:
    with FakeLLM() as fake:
        yield fake


@pytest.fixture(scope="module")
def provider_id(client: TestClient, llm: FakeLLM) -> int:
    made = client.post(
        "/agent/providers", json={"name": "Turns", "base_url": llm.base_url, "model": "fake-vision"}
    )
    return made.json()["id"]


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> list[Callable[[], None]]:
    """Turns that were started wait here until the test runs them."""
    turns: list[Callable[[], None]] = []
    monkeypatch.setattr(turn._executor, "submit", lambda run, *args: turns.append(lambda: run(*args)))
    return turns


@pytest.fixture
def refusing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The next turn cannot be handed to a worker."""
    submit = turn._executor.submit

    def refuse_once(*args: object) -> None:
        monkeypatch.setattr(turn._executor, "submit", submit)
        raise RuntimeError("no worker")

    monkeypatch.setattr(turn._executor, "submit", refuse_once)


@pytest.fixture
def receiver() -> Iterator[Receiver]:
    found = Receiver()
    yield found
    found.close()
