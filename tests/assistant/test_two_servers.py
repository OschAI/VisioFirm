"""Two servers on one database: what a person answers or says is taken once."""

from __future__ import annotations

import time

import pytest

from tests.assistant.chatting import awaiting_approval, messages, say, server_gone
from visiofirm.agent.chat import conversation, live
from visiofirm.agent.tools import ToolResult
from visiofirm.db import agent_sessions


@pytest.fixture
def as_it_is_read(monkeypatch):
    """Something another server does just after this one has read the session, under its own claim."""

    def happens(what) -> None:
        read = conversation.get_session

        def late(session_id, user_id=None):
            found = read(session_id, user_id)
            if user_id is None and live.is_running(session_id):
                monkeypatch.setattr(conversation, "get_session", read)
                with monkeypatch.context() as elsewhere:
                    elsewhere.setattr(live, "_running", {})  # each server knows its own turns alone
                    what()
            return found

        monkeypatch.setattr(conversation, "get_session", late)

    return happens


@pytest.mark.parametrize("other", [True, False])
def test_one_approval_runs_once(client, project, provider_id, held, as_it_is_read, other):
    url = awaiting_approval(client, project)
    answer = {"tool_call_id": "call_1", "provider_id": provider_id}

    def answered_there() -> None:
        assert client.post(f"{url}/approvals", json={**answer, "approve": other}).status_code == 202

    as_it_is_read(answered_there)
    assert client.post(f"{url}/approvals", json={**answer, "approve": True}).status_code == 409
    said = [m["content"]["type"] for m in messages(client, url.rsplit("/", 1)[1]) if m["role"] == "event"]
    assert said == ["approval_required", "approved" if other else "rejected"]
    assert len(held) == 1


def test_of_two_messages_one_starts_a_turn(client, project, provider_id, held, as_it_is_read):
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    url = f"/agent/sessions/{session_id}/messages"

    def said_there() -> None:
        assert client.post(url, json={"text": "there", "provider_id": provider_id}).status_code == 202

    as_it_is_read(said_there)
    assert client.post(url, json={"text": "here", "provider_id": provider_id}).status_code == 409
    assert [m["content"]["text"] for m in messages(client, session_id)] == ["there"] and len(held) == 1


def test_a_message_sent_during_a_run_of_another_server_is_refused(client, project, provider_id, held):
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    url, body = f"/agent/sessions/{session_id}/messages", {"text": "hi", "provider_id": provider_id}
    assert client.post(url, json=body).status_code == 202
    live._running.clear()  # as another server sees it, which knows its own turns alone
    assert client.post(url, json=body).status_code == 409 and len(held) == 1
    server_gone(session_id)
    assert client.post(url, json=body).status_code == 202


def test_a_turn_tells_that_it_is_at_work(client, project, llm, provider_id, monkeypatch):
    """However long a model or a tool takes, and only as long as it runs."""
    from visiofirm.agent.chat import turn

    monkeypatch.setattr(live, "BEAT_SECONDS", 0.02)
    told: list[tuple[str, str]] = []

    def slow(ctx, name, *args, **how) -> ToolResult:
        before = agent_sessions.by_id(ctx.session_id)["updated_at"]
        deadline = time.time() + 10
        while (now := agent_sessions.by_id(ctx.session_id)["updated_at"]) == before:
            assert time.time() < deadline
            time.sleep(0.01)
        told.append((before, now))
        return ToolResult(text="done")

    monkeypatch.setattr(turn.tools, "call", slow)
    session_id, _ = say(
        client, llm, provider_id, project, {"tools": [("get_project", {})]}, {"text": "Done."}
    )
    assert told and told[0][0] < told[0][1]
    after = agent_sessions.by_id(session_id)["updated_at"]
    time.sleep(0.1)
    assert agent_sessions.by_id(session_id)["updated_at"] == after


def test_the_question_and_its_status_are_stored_at_once(client, project, llm, provider_id, held, monkeypatch):
    """Or an answer that reaches another server finds a question of a session that does not wait."""
    seen: list[str] = []
    change = agent_sessions.change

    def watch(session_id: str, **values: str) -> None:
        change(session_id, **values)
        if any(m["content"].get("type") == "approval_required" for m in conversation.messages(session_id)):
            seen.append(agent_sessions.status_of(session_id))

    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    llm.script[:] = [{"tools": [("discard_predictions", {"project": project})]}]
    client.post(f"/agent/sessions/{session_id}/messages", json={"text": "x", "provider_id": provider_id})
    monkeypatch.setattr(agent_sessions, "change", watch)
    held[0]()
    assert seen and set(seen) == {"waiting"}
