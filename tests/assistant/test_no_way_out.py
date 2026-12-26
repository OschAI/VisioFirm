"""A question is stored only by a run that still has the conversation, and none leaves it stuck."""

from __future__ import annotations

import pytest

from tests.assistant.chatting import messages, server_gone, wait_idle
from visiofirm.agent import chat
from visiofirm.agent.chat import conversation, live, turn
from visiofirm.agent.tools import ToolResult
from visiofirm.db import agent_sessions

DELETES = {"tools": [("discard_predictions", {})]}


@pytest.fixture
def url(client, project) -> str:
    return f"/agent/sessions/{client.post('/agent/sessions', json={'project': project}).json()['id']}"


def _say(client, url: str, provider_id: int, expected: int = 202) -> None:
    answer = client.post(f"{url}/messages", json={"text": "go", "provider_id": provider_id})
    assert answer.status_code == expected, answer.text


def _elsewhere(monkeypatch, what) -> None:
    """Something that reaches another server, which knows its own turns alone."""
    with monkeypatch.context() as there:
        there.setattr(live, "_running", {})
        what()


def _kinds(client, url: str) -> list[str]:
    said = messages(client, url.rsplit("/", 1)[1])
    return [m["content"].get("type") or m["role"] for m in said]


@pytest.fixture
def during_the_preview(monkeypatch):
    """What another server does while this one works out what a call would change."""

    def happens(what) -> None:
        def preview(*_: object) -> ToolResult:
            _elsewhere(monkeypatch, what)
            return ToolResult(data={"would_delete": 1})

        monkeypatch.setattr(turn.tools, "preview", preview)

    return happens


def test_a_run_taken_over_during_the_preview_asks_nothing(
    client, url, llm, provider_id, held, during_the_preview
) -> None:
    def taken_over() -> None:
        server_gone(url.rsplit("/", 1)[1])
        _say(client, url, provider_id)

    during_the_preview(taken_over)
    _say(client, url, provider_id)
    llm.script[:] = [DELETES]
    held[0]()
    assert "approval_required" not in _kinds(client, url)
    assert client.get(url).json()["status"] == "running"  # the other run's


@pytest.mark.parametrize("where", ["here", "on another server"])
def test_a_stop_during_the_preview_ends_the_run(
    client, url, llm, provider_id, held, during_the_preview, monkeypatch, where
) -> None:
    def stopped() -> None:
        if where == "here":
            monkeypatch.setattr(live, "_running", mine)
        assert client.post(f"{url}/stop").json() == {"stopping": True}

    during_the_preview(stopped)
    _say(client, url, provider_id)
    mine = live._running
    llm.script[:] = [DELETES]
    held[0]()
    assert _kinds(client, url) == ["user", "assistant", "stopped"]
    assert client.get(url).json()["status"] == "idle"


@pytest.fixture
def stuck(client, url, provider_id) -> str:
    """The session waits for an answer to a call that a later run has left behind."""
    session_id = url.rsplit("/", 1)[1]
    call = {"id": "call_1", "name": "discard_predictions", "arguments": {}}
    chat.append(session_id, "assistant", {"text": "", "tool_calls": [call]})
    chat.append(session_id, "tool", {"tool_call_id": "call_1", "text": "It may have run."})
    chat.append(session_id, "user", {"text": "go on"})
    chat.append(session_id, "assistant", {"text": "Here."})
    chat.append(
        session_id, "event", {"type": "approval_required", "tool_call_id": "call_1"}, status="waiting"
    )
    answer = {"tool_call_id": "call_1", "provider_id": provider_id, "approve": True}
    assert client.post(f"{url}/approvals", json=answer).status_code == 409
    return url


def test_a_question_of_no_run_lapses_with_the_next_message(client, stuck, llm, provider_id) -> None:
    assert client.get(stuck).json()["status"] == "idle"  # so that the panel lets one write
    assert client.get(f"{stuck}/messages").json()["session"]["status"] == "idle"
    llm.script[:] = [{"text": "Still here."}]
    _say(client, stuck, provider_id)
    wait_idle(client, stuck.rsplit("/", 1)[1])
    assert messages(client, stuck.rsplit("/", 1)[1])[-1]["content"]["text"] == "Still here."


def test_a_question_of_no_run_lapses_with_stop(client, stuck) -> None:
    session_id = stuck.rsplit("/", 1)[1]
    assert client.post(f"{stuck}/stop").json() == {"stopping": True}
    assert agent_sessions.status_of(session_id) == "idle"
    assert client.post(f"{stuck}/stop").json() == {"stopping": False}


@pytest.mark.parametrize("ends", ["as it should", "with an error"])
def test_a_run_that_ends_after_it_was_taken_over_leaves_the_status(
    client, url, provider_id, held, monkeypatch, ends
) -> None:
    session_id = url.rsplit("/", 1)[1]

    def drive(self) -> str:
        server_gone(session_id)
        _elsewhere(monkeypatch, lambda: _say(client, url, provider_id))
        if ends == "with an error":
            raise RuntimeError("late")
        return "idle"

    monkeypatch.setattr(turn._Turn, "drive", drive)
    _say(client, url, provider_id)
    held[0]()
    assert agent_sessions.status_of(session_id) == "running" and _kinds(client, url) == ["user", "user"]


def test_a_stop_between_two_calls_keeps_the_second_from_running(
    client, url, llm, provider_id, held, monkeypatch
) -> None:
    ran: list[str] = []

    def call(ctx, name, *args, **how) -> ToolResult:
        ran.append(name)
        return ToolResult(text="done")

    append = conversation.append

    def and_then_stopped(session_id, role, *args, **how) -> int:
        seq = append(session_id, role, *args, **how)
        if role == "tool":
            agent_sessions.stop(session_id)
        return seq

    monkeypatch.setattr(turn.tools, "call", call)
    monkeypatch.setattr(conversation, "append", and_then_stopped)
    _say(client, url, provider_id)
    llm.script[:] = [{"tools": [("get_project", {}), ("list_projects", {})]}]
    held[0]()
    assert ran == ["get_project"] and _kinds(client, url)[-1] == "stopped"
