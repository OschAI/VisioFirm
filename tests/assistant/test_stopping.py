"""Stopping a turn, and freeing a conversation whose server is gone."""

from __future__ import annotations

import threading

import pytest

from tests.assistant.chatting import awaiting_approval, messages, server_gone, wait_idle
from visiofirm.agent import chat
from visiofirm.agent.chat import conversation, live


def test_stop_frees_a_session_whose_server_is_gone(client, project, llm, provider_id):
    """It was working when its server was killed, so no turn runs behind its "running"."""
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    url = f"/agent/sessions/{session_id}"
    server_gone(session_id)
    assert client.post(f"{url}/stop").json() == {"stopping": True}
    assert client.get(url).json()["status"] == "idle"
    llm.script[:] = [{"text": "Here."}]
    sent = client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id})
    assert sent.status_code == 202
    wait_idle(client, session_id)
    assert messages(client, session_id)[-1]["content"]["text"] == "Here."


def test_stop_leaves_a_session_that_is_not_working(client, project):
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    assert client.post(f"/agent/sessions/{session_id}/stop").json() == {"stopping": False}
    assert client.get(f"/agent/sessions/{session_id}").json()["status"] == "idle"


def test_stop_leaves_a_pending_approval(client, project):
    url = awaiting_approval(client, project)
    before = client.get(f"{url}/messages").json()
    assert client.post(f"{url}/stop").json() == {"stopping": False}
    assert client.get(f"{url}/messages").json() == before
    assert before["session"]["status"] == "waiting"


@pytest.fixture
def busy_database():
    """Another writer holds the database until the test lets go."""
    from visiofirm.db.engine import get_engine

    if get_engine().dialect.name != "sqlite":
        pytest.skip("Only SQLite has one writer for the whole database")
    with get_engine().connect() as other:
        other.exec_driver_sql("BEGIN IMMEDIATE")
        yield other
        other.rollback()


def test_stop_on_an_idle_session_waits_for_no_writer(client, project, request):
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    request.getfixturevalue("busy_database")
    stopped = client.post(f"/agent/sessions/{session_id}/stop")
    assert stopped.status_code == 200 and stopped.json() == {"stopping": False}


def test_a_stop_that_waits_to_write_holds_up_no_other_session(client, project, provider_id, held, request):
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import event

    from visiofirm.db.engine import get_engine

    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    url = f"/agent/sessions/{session_id}"
    conversation.set_status(session_id, "running")
    other = request.getfixturevalue("busy_database")
    writing = threading.Event()

    def watch(conn, cursor, statement, *rest) -> None:
        if statement.startswith(("BEGIN IMMEDIATE", "UPDATE agent_session")):
            writing.set()

    event.listen(get_engine(), "before_cursor_execute", watch)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            stopping = pool.submit(chat.stop, session_id, client.get("/me").json()["id"])
            try:
                assert writing.wait(5)
                assert live._lock.acquire(timeout=3), "every session waits for this one's write"
                live._lock.release()
                assert client.get(url).json()["status"] == "running"
            finally:
                other.rollback()
            assert stopping.result() is True
    finally:
        event.remove(get_engine(), "before_cursor_execute", watch)
    body = {"text": "hi", "provider_id": provider_id}
    assert client.post(f"{url}/messages", json=body).status_code == 409  # its server may be at work yet
    server_gone(session_id)
    assert client.post(f"{url}/messages", json=body).status_code == 202
    held[0]()


def test_after_stop_the_other_calls_of_an_answer_do_not_run(
    client, project, llm, provider_id, held, monkeypatch
):
    from visiofirm.agent.chat import turn
    from visiofirm.agent.tools import ToolResult

    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    url, ran = f"/agent/sessions/{session_id}", []

    def stopped_meanwhile(ctx, name, args, **how) -> ToolResult:
        ran.append(name)
        assert client.post(f"{url}/stop").json() == {"stopping": True}
        return ToolResult(text="done")

    monkeypatch.setattr(turn.tools, "call", stopped_meanwhile)
    llm.script[:] = [{"tools": [("get_project", {}), ("list_images", {}), ("class_balance", {})]}]
    client.post(f"{url}/messages", json={"text": "go", "provider_id": provider_id})
    held[0]()
    assert ran == ["get_project"]
    assert messages(client, session_id)[-1]["content"] == {"type": "stopped"}


def test_stop_while_the_model_thinks_is_said_after_its_answer(
    client, project, provider_id, held, monkeypatch
):
    from visiofirm.agent.chat import turn
    from visiofirm.agent.llm import Completion

    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    url = f"/agent/sessions/{session_id}"

    def thinks(*args: object) -> Completion:
        client.post(f"{url}/stop")
        return Completion("Hello.")

    monkeypatch.setattr(turn.llm, "complete", thinks)
    client.post(f"{url}/messages", json={"text": "go", "provider_id": provider_id})
    held[0]()
    said = [m["content"] for m in messages(client, session_id)]
    assert said[-2]["text"] == "Hello." and said[-1] == {"type": "stopped"}
