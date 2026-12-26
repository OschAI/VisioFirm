"""A run that another server stops or takes over, and a call somebody approved that no second run repeats."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest

from tests.assistant.chatting import awaiting_approval, messages, server_gone, wait_idle
from visiofirm.agent.chat import live, turn
from visiofirm.agent.tools import ToolResult
from visiofirm.db import agent_sessions
from visiofirm.db.engine import get_engine

SLOW, DELETES = "get_project", "discard_predictions"


class Tools:
    """Stands in for the tools: notes each call, and the slow one ends when the test says so."""

    def __init__(self) -> None:
        self.ran: list[str] = []
        self.started, self.go_on = threading.Event(), threading.Event()

    def __call__(self, ctx, name, *args, **how) -> ToolResult:
        self.ran.append(name)
        if name == SLOW:
            self.started.set()
            assert self.go_on.wait(20)
        return ToolResult(text=f"{name} is done")


@pytest.fixture
def ran(monkeypatch) -> Iterator[Tools]:
    found = Tools()
    monkeypatch.setattr(turn.tools, "call", found)
    yield found
    found.go_on.set()


def _elsewhere(monkeypatch) -> None:
    """From here on the requests reach another server, which knows its own turns alone."""
    monkeypatch.setattr(live, "_running", {})


def _until(true: Callable[[], object]) -> None:
    deadline = time.time() + 20
    while not true():
        assert time.time() < deadline
        time.sleep(0.01)


@pytest.fixture
def at_work(client, project, llm, provider_id, ran) -> str:
    """The address of a session whose turn is in the slow tool."""
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    llm.script[:] = [{"tools": [(SLOW, {})]}]
    _say(client, f"/agent/sessions/{session_id}", provider_id)
    assert ran.started.wait(20)
    return f"/agent/sessions/{session_id}"


def _say(client, url: str, provider_id: int, expected: int = 202) -> str:
    answer = client.post(f"{url}/messages", json={"text": "go", "provider_id": provider_id})
    assert answer.status_code == expected, answer.text
    return answer.text


def _results(client, url: str) -> list[tuple[str, str]]:
    said = messages(client, url.rsplit("/", 1)[1])
    return [(m["content"]["tool_call_id"], m["content"]["text"]) for m in said if m["role"] == "tool"]


def test_a_stop_on_another_server_ends_the_run_and_lets_no_second_start(
    client, provider_id, llm, ran, at_work, monkeypatch
) -> None:
    _elsewhere(monkeypatch)
    for _ in range(2):  # pressed again, it is still being stopped
        assert client.post(f"{at_work}/stop").json() == {"stopping": True}
        assert client.get(at_work).json()["status"] == "running"
        assert "being stopped" in _say(client, at_work, provider_id, 409)
    ran.go_on.set()
    _until(lambda: client.get(at_work).json()["status"] == "idle")
    assert messages(client, at_work.rsplit("/", 1)[1])[-1]["content"]["type"] == "stopped"
    assert ran.ran == [SLOW] and client.post(f"{at_work}/stop").json() == {"stopping": False}
    llm.script[:] = [{"text": "Here again."}]
    _say(client, at_work, provider_id)
    assert wait_idle(client, at_work.rsplit("/", 1)[1])["status"] == "idle"


def test_the_beat_hears_a_stop_from_another_server(monkeypatch, client, project) -> None:
    """While the model or a tool is still at it, so that the run's own server knows, too."""
    monkeypatch.setattr(live, "BEAT_SECONDS", 0.02)
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    with live.claimed(session_id):
        assert agent_sessions.claim(agent_sessions.by_id(session_id))
        flag = live.stop_flag(session_id)
        with live.beating(session_id):
            assert not flag.wait(0.1)
            assert agent_sessions.stop(session_id)
            assert flag.wait(20)
    live.release(session_id)


def test_a_run_that_was_taken_over_does_nothing_more(
    client, provider_id, llm, ran, at_work, monkeypatch
) -> None:
    """Its server stood still for over a minute, in a tool, and another one goes on with the conversation."""
    _elsewhere(monkeypatch)
    server_gone(at_work.rsplit("/", 1)[1])
    llm.script[:] = [{"tools": [(DELETES, {"confirm": True})]}, {"text": "Deleted."}, {"text": "Too much."}]
    _say(client, at_work, provider_id)
    assert wait_idle(client, at_work.rsplit("/", 1)[1])["status"] == "waiting"
    ended, release = threading.Event(), live.release
    monkeypatch.setattr(live, "release", lambda session_id: (release(session_id), ended.set()))
    ran.go_on.set()
    assert ended.wait(20)
    assert client.get(at_work).json()["status"] == "waiting"  # and not idle: the question is still open
    question = messages(client, at_work.rsplit("/", 1)[1])[-1]["content"]
    answer = {"tool_call_id": question["tool_call_id"], "provider_id": provider_id, "approve": True}
    assert client.post(f"{at_work}/approvals", json=answer).status_code == 202
    wait_idle(client, at_work.rsplit("/", 1)[1])
    assert ran.ran == [SLOW, DELETES]
    (slow, told), (deleted, _) = _results(client, at_work)
    assert "may have run" in told and slow != deleted and len(llm.script) == 1


def test_a_run_that_was_stopped_as_lost_does_not_go_on(client, llm, ran, at_work, monkeypatch) -> None:
    _elsewhere(monkeypatch)
    server_gone(at_work.rsplit("/", 1)[1])
    assert client.post(f"{at_work}/stop").json() == {"stopping": True}
    assert client.get(at_work).json()["status"] == "idle"
    llm.script[:] = [{"tools": [(DELETES, {"confirm": False})]}]
    ran.go_on.set()
    _until(lambda: messages(client, at_work.rsplit("/", 1)[1])[-1]["content"].get("type") == "stopped")
    assert ran.ran == [SLOW] and len(llm.script) == 1


def test_a_run_that_waited_too_long_for_its_turn_does_not_start(
    client, project, llm, provider_id, held, monkeypatch
) -> None:
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    url = f"/agent/sessions/{session_id}"
    _say(client, url, provider_id)
    first = live._running.copy()
    server_gone(session_id)
    _say(client, url, provider_id)
    second = live._running.copy()
    llm.script[:] = [{"text": "Once."}, {"text": "Twice."}]
    monkeypatch.setattr(live, "_running", first)
    held[0]()
    assert client.get(url).json()["status"] == "running" and len(llm.script) == 2
    monkeypatch.setattr(live, "_running", second)
    held[1]()
    assert [m["role"] for m in messages(client, session_id)] == ["user", "user", "assistant"]


def test_an_approved_call_that_was_begun_is_never_run_again(
    client, project, llm, provider_id, held, ran
) -> None:
    url = awaiting_approval(client, project)
    session_id = url.rsplit("/", 1)[1]
    answer = {"tool_call_id": "call_1", "provider_id": provider_id, "approve": True}
    assert client.post(f"{url}/approvals", json=answer).status_code == 202
    assert agent_sessions.take(session_id, "call_1") and not agent_sessions.take(session_id, "call_1")
    llm.script[:] = [{"text": "I will look."}]
    held[0]()
    ((_, told),) = _results(client, url)
    assert ran.ran == [] and "may have run" in told
    said = messages(client, session_id)
    assert said[-1]["content"]["text"] == "I will look."
    assert said[2]["content"] == {
        "type": "approved",
        "tool_call_id": "call_1",
    }  # as before, to whoever reads it


def test_an_approved_call_is_marked_before_it_starts(client, project, llm, provider_id, held, monkeypatch):
    marked: list[bool] = []

    def look(ctx, name, *args, **how) -> ToolResult:
        marked.append(not agent_sessions.take(ctx.session_id, "call_1"))
        return ToolResult(text="done")

    monkeypatch.setattr(turn.tools, "call", look)
    url = awaiting_approval(client, project)
    answer = {"tool_call_id": "call_1", "provider_id": provider_id, "approve": True}
    assert client.post(f"{url}/approvals", json=answer).status_code == 202
    llm.script[:] = [{"text": "Done."}]
    held[0]()
    assert marked == [True] and [text for _, text in _results(client, url)] == ["done"]


@pytest.mark.parametrize("ahead", [timedelta(minutes=5), -timedelta(minutes=5)], ids=["ahead", "behind"])
def test_a_server_with_another_clock_takes_over_no_run(client, provider_id, ran, at_work, monkeypatch, ahead):
    """The minute of silence is by the database's clock. SQLite has none: its servers are on one machine."""
    if get_engine().dialect.name != "postgresql":
        pytest.skip("needs a database with a clock of its own")
    now = agent_sessions._now
    monkeypatch.setattr(agent_sessions, "_now", lambda: now() + ahead)
    _elsewhere(monkeypatch)
    assert "already running" in _say(client, at_work, provider_id, 409)
    server_gone(at_work.rsplit("/", 1)[1])
    _say(client, at_work, provider_id)
    ran.go_on.set()
    wait_idle(client, at_work.rsplit("/", 1)[1])  # or it would run on into the next test
