"""An approval is the person's own: no agent, service account or read-only token answers one, or uses it up."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert

from tests.assistant.chatting import awaiting_approval, messages
from visiofirm.accounts import tokens
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username
from visiofirm.agent import mcp_setup
from visiofirm.agent.chat import turn
from visiofirm.db.engine import transaction
from visiofirm.db.organisations import Role, get_organisation_store
from visiofirm.db.tables import service_account
from visiofirm.db.users import get_account_store

URL = "http://testserver/api/v1"


def _with(client: TestClient, raw: str, **headers: str) -> TestClient:
    return TestClient(client.app, base_url=URL, headers={"Authorization": f"Bearer {raw}", **headers})


def _token(client: TestClient, user_id: int, **how: object) -> TestClient:
    return _with(client, tokens.create(user_id, "held", **how)[0])


AGENTS = {
    "an MCP client's": {"client_id": "mcp:x", "scopes": ["read", "write"]},
    "an application's": {"kind": "oauth", "client_id": "app"},
    "a read-only one": {"scopes": ["read"]},
}


@pytest.fixture(autouse=True)
def mcp_on(user_id) -> None:
    mcp_setup.set_enabled(user_id, True)


def _is_refused(asker: TestClient, client: TestClient, url: str, answer: dict) -> None:
    before = messages(client, url.rsplit("/", 1)[1])
    for approve in (True, False):
        refused = asker.post(f"{url}/approvals", json={**answer, "approve": approve})
        assert refused.status_code == 403, refused.text
        assert "the person of this" in refused.text or "read-only" in refused.text
    assert messages(client, url.rsplit("/", 1)[1]) == before
    assert client.get(url).json()["status"] == "waiting"


@pytest.mark.parametrize("held_by", AGENTS)
def test_a_token_that_is_not_the_persons_cannot_answer(
    client, project, provider_id, user_id, held, held_by
) -> None:
    url = awaiting_approval(client, project)
    answer = {"tool_call_id": "call_1", "provider_id": provider_id}
    _is_refused(_token(client, user_id, **AGENTS[held_by]), client, url, answer)
    # The question is still there for the person.
    assert client.post(f"{url}/approvals", json={**answer, "approve": False}).status_code == 202


def test_a_request_marked_as_an_agents_cannot_answer(client, project, provider_id, held) -> None:
    url = awaiting_approval(client, project)
    key = client.headers["Authorization"].removeprefix("Bearer ")
    agent = _with(client, key, **{"X-VisioFirm-Agent-Session": url.rsplit("/", 1)[1]})
    _is_refused(agent, client, url, {"tool_call_id": "call_1", "provider_id": provider_id})
    assert not held


@pytest.mark.parametrize("how", ["session", "token"])
def test_the_person_answers_signed_in_or_with_a_token(
    client, browser, project, provider_id, user_id, held, how
) -> None:
    url = awaiting_approval(client, project)
    person = browser if how == "session" else _token(client, user_id, scopes=["read", "write"])
    answer = {"tool_call_id": "call_1", "provider_id": provider_id, "approve": True}
    assert person.post(f"{url}/approvals", json=answer).status_code == 202 and len(held) == 1


@pytest.fixture
def service(client, project, llm, user_id) -> TestClient:
    """A service account of the project's organisation, with an endpoint of its own."""
    from visiofirm.accounts.administrators import admins, set_admins

    name = f"svc{uuid.uuid4().hex[:8]}"
    create_user("Service", "Account", name, f"{name}@service.test", "pw-long-enough", "acme")
    robot = get_user_by_username(name).id
    orgs = get_organisation_store()
    org_id = orgs.create_organisation(name, owner_id=user_id).org_id
    orgs.transfer_project(project_root(project).name, org_id)
    orgs.add_member(org_id, robot, Role.EDITOR)
    with transaction() as conn:
        conn.execute(insert(service_account).values(org_id=org_id, user_id=robot, name=name))
    before = admins()
    set_admins([*before, robot])  # the fake model is on localhost
    asker = _token(client, robot, kind="service")
    made = asker.post("/agent/providers", json={"name": "Own", "base_url": llm.base_url, "model": "fake"})
    assert made.status_code == 201, made.text
    yield asker
    set_admins(before)
    get_account_store().set_disabled(robot, True)


def _service_user(service: TestClient) -> int:
    return service.get("/me").json()["id"]


@pytest.mark.parametrize("held_by", ["a personal token", "its API key"])
def test_a_service_account_is_no_person_whatever_it_holds(client, service, project, held, held_by) -> None:
    user_id = _service_user(service)
    key = generate_api_key(user_id)
    asker = _with(client, key) if held_by == "its API key" else _token(client, user_id, kind="pat")
    url = awaiting_approval(service, project)
    _is_refused(asker, service, url, {"tool_call_id": "call_1"})
    assert not held


@pytest.mark.parametrize("marked", [False, True], ids=["", "with an agent session"])
def test_a_service_account_cannot_answer_its_own_question_which_lapses(
    client, service, project, llm, held, monkeypatch, marked
) -> None:
    ran: list[str] = []
    monkeypatch.setattr(turn.tools, "call", lambda ctx, name, *args, **how: ran.append(name))
    url = awaiting_approval(service, project)
    if marked:
        service.headers["X-VisioFirm-Agent-Session"] = url.rsplit("/", 1)[1]
    _is_refused(service, service, url, {"tool_call_id": "call_1"})
    # Nobody else can open the conversation, so it goes on with the next message, without the call.
    llm.script[:] = [{"text": "Then not."}]
    assert service.post(f"{url}/messages", json={"text": "go on"}).status_code == 202
    held[0]()
    said = messages(service, url.rsplit("/", 1)[1])
    assert not ran and said[-1]["content"]["text"] == "Then not."
    (reply,) = (m["content"] for m in said if m["role"] == "tool")
    assert reply["is_error"] and "not run" in reply["text"]
