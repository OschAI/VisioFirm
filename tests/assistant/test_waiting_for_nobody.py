"""No route of the assistant asks the database in the thread that answers everybody."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, event

from visiofirm.api.deps import current_user


@pytest.fixture
def on_the_loop(client) -> Iterator[list[str]]:
    """The statements sent from that thread by the routes; signing the caller in is not theirs."""
    from visiofirm.accounts.user import User, get_user_by_id

    me = User.of(get_user_by_id(client.get("/me").json()["id"]))
    client.app.dependency_overrides[current_user] = lambda: me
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
    del client.app.dependency_overrides[current_user]


def test_no_route_holds_up_the_others(client, project, llm, provider_id, on_the_loop) -> None:
    session = client.post("/agent/sessions", json={"project": project, "provider_id": provider_id}).json()
    url = f"/agent/sessions/{session['id']}"
    another = {"name": "Another", "base_url": llm.base_url, "model": "m"}
    made = client.post("/agent/providers", json=another).json()["id"]
    asked = [
        client.get("/agent/tools"),
        client.post("/agent/tools/get_project", json={"arguments": {"project": project}}),
        client.get("/agent/sessions"),
        client.get(url),
        client.get(f"{url}/messages"),
        client.post(f"{url}/stop"),
        client.get("/agent/providers"),
        client.patch(f"/agent/providers/{made}", json={"name": "Other"}),
        client.get(f"/agent/providers/{made}/models"),
        client.delete(f"/agent/providers/{made}"),
        client.get("/agent/usage"),
        client.get("/agent/status"),
        client.get("/agent/mcp"),
        client.delete(url),
    ]
    assert [answer.status_code for answer in asked if answer.status_code >= 300] == []
    assert on_the_loop == []


def test_switching_mcp_does_not_either(browser, on_the_loop) -> None:
    assert browser.put("/agent/mcp", json={"enabled": False}).status_code == 200
    assert browser.put("/agent/mcp", json={"enabled": True}).status_code == 200
    assert on_the_loop == []
