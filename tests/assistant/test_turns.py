"""A turn of the conversation, against a scripted model: its tools, its messages and its end."""

from __future__ import annotations

import threading
import time

import pytest

from tests.assistant.chatting import (
    awaiting_approval,
    just_before_the_claim,
    messages,
    server_gone,
    wait_idle,
)
from visiofirm.agent import chat
from visiofirm.agent.chat import conversation, live


def test_chat_runs_tools_and_sees_images(client, project, llm, provider_id):
    session = client.post("/agent/sessions", json={"project": project, "provider_id": provider_id}).json()
    llm.script[:] = [
        {"tools": [("list_images", {"project": project, "limit": 5})]},
        {
            "tools": [
                (
                    "write_predictions",
                    {
                        "project": project,
                        "image": "c0.png",
                        "predictions": [{"label": "car", "bbox": [5, 5, 40, 30], "confidence": 0.7}],
                    },
                )
            ]
        },
        {"tools": [("view_image", {"project": project, "image": "c0.png", "overlay": "predictions"})]},
        {"text": "I proposed one car on c0.png for review."},
    ]
    llm.requests.clear()
    sent = client.post(
        f"/agent/sessions/{session['id']}/messages", json={"text": "label c0", "provider_id": provider_id}
    )
    assert sent.status_code == 202, sent.text
    assert wait_idle(client, session["id"])["status"] == "idle"
    history = messages(client, session["id"])
    roles = [m["role"] for m in history]
    assert roles == ["user", "assistant", "tool", "assistant", "tool", "assistant", "tool", "assistant"]
    assert history[-1]["content"]["text"].startswith("I proposed")
    # The request after view_image carried the rendered image as a user message.
    last = llm.requests[-1]
    assert last["messages"][0]["role"] == "system" and project in last["messages"][0]["content"]
    image_parts = [
        p
        for m in last["messages"]
        if isinstance(m.get("content"), list)
        for p in m["content"]
        if p.get("type") == "image_url"
    ]
    assert image_parts and image_parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert {t["function"]["name"] for t in last["tools"]} >= {"view_image", "detect", "write_predictions"}
    # The agent's work is a prediction, by this session.
    rows = client.get(f"/projects/{project}/images/c0.png/annotations").json()["predictions"]
    assert rows[0]["origin"] == f"agent:{session['id']}"
    # Usage was recorded.
    usage = client.get("/agent/usage").json()
    assert usage["total"]["prompt_tokens"] >= 400


def test_message_to_a_running_session_is_refused_and_not_kept(client, project, llm, provider_id, held):
    session = client.post("/agent/sessions", json={"project": project}).json()
    url = f"/agent/sessions/{session['id']}"
    first = client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id})
    assert first.status_code == 202 and first.json()["seq"] == 1
    assert client.get(url).json()["status"] == "running"
    second = client.post(f"{url}/messages", json={"text": "hello?", "provider_id": provider_id})
    assert second.status_code == 409
    llm.script[:] = [{"text": "Good morning."}]
    held[0]()
    assert len(held) == 1
    assert [m["content"]["text"] for m in messages(client, session["id"])] == ["hi", "Good morning."]


def test_a_message_to_a_waiting_session_leaves_it_waiting(client, project, provider_id, held):
    url = awaiting_approval(client, project)
    before = client.get(f"{url}/messages").json()
    refused = client.post(f"{url}/messages", json={"text": "hello?", "provider_id": provider_id})
    assert refused.status_code == 400
    after = client.get(f"{url}/messages").json()
    assert after == before and after["session"]["status"] == "waiting" and not after["session"]["running"]
    assert not held


def test_a_message_is_refused_when_the_turn_pauses_as_it_is_sent(
    client, project, provider_id, held, monkeypatch
):
    url = awaiting_approval(client, project)
    session_id = url.rsplit("/", 1)[1]
    conversation.set_status(session_id, "idle")
    before = client.get(f"{url}/messages").json()["messages"]
    just_before_the_claim(monkeypatch, lambda: conversation.set_status(session_id, "waiting"))
    refused = client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id})
    assert refused.status_code == 400
    after = client.get(f"{url}/messages").json()
    assert after["messages"] == before and after["session"]["status"] == "waiting" and not held


def test_a_message_that_cannot_be_stored_cancels_nothing(client, project, provider_id, held, monkeypatch):
    from visiofirm.db import agent_journal as journal

    url = awaiting_approval(client, project)
    conversation.set_status(url.rsplit("/", 1)[1], "idle")
    before = client.get(f"{url}/messages").json()["messages"]
    store = journal.append_entries

    def fail(session_id, role, contents):
        if role == "user":
            raise OSError("disk full")
        return store(session_id, role, contents)

    monkeypatch.setattr(journal, "append_entries", fail)
    failed = client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id})
    assert failed.status_code == 500 and not held
    assert client.get(f"{url}/messages").json()["messages"] == before


def test_a_title_that_cannot_be_stored_refuses_the_message(client, provider_id, held):
    """Or the caller would hear of a failure for a message that was taken."""
    from sqlalchemy import event

    from visiofirm.db.engine import get_engine

    session_id = client.post("/agent/sessions", json={}).json()["id"]
    url = f"/agent/sessions/{session_id}"

    def fail(conn, cursor, statement, *rest) -> None:
        if statement.startswith("UPDATE agent_session SET") and "title" in statement:
            raise OSError("disk full")

    event.listen(get_engine(), "before_cursor_execute", fail)
    try:
        failed = client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id})
    finally:
        event.remove(get_engine(), "before_cursor_execute", fail)
    assert failed.status_code == 500 and not held
    after = client.get(f"{url}/messages").json()
    assert after["messages"] == [] and not after["session"]["running"]


def test_messages_written_at_once_are_all_kept(client, project):
    from concurrent.futures import ThreadPoolExecutor

    from visiofirm.db import agent_journal as journal

    session = client.post("/agent/sessions", json={"project": project}).json()

    def write(i: int) -> None:
        # The conversation and the undo journal number their rows together.
        if i % 2:
            chat.append(session["id"], "user", {"text": str(i)})
        else:
            journal.append_entries(session["id"], "user", [{"text": str(i)}])

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(40)))
    written = messages(client, session["id"])
    assert [m["seq"] for m in written] == list(range(1, 41))
    assert {m["content"]["text"] for m in written} == {str(i) for i in range(40)}


@pytest.mark.parametrize("before", ["idle", "running"])
def test_a_turn_that_cannot_start_leaves_the_session_usable(
    client, project, llm, provider_id, refusing, before
):
    """Also a session a stopped server left "running": nothing runs it, so it goes back to idle."""
    session = client.post("/agent/sessions", json={"project": project}).json()
    if before == "running":
        server_gone(session["id"])
    url = f"/agent/sessions/{session['id']}"
    failed = client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id})
    assert failed.status_code == 500
    after = client.get(url).json()
    assert after["status"] == "idle" and not after["running"]
    llm.script[:] = [{"text": "Here."}]
    again = client.post(f"{url}/messages", json={"text": "again", "provider_id": provider_id})
    assert again.status_code == 202
    wait_idle(client, session["id"])
    assert messages(client, session["id"])[-1]["content"]["text"] == "Here."


def test_a_turn_that_fails_as_it_begins_does_not_stay_running(
    client, project, provider_id, held, monkeypatch
):
    session = client.post("/agent/sessions", json={"project": project}).json()
    url = f"/agent/sessions/{session['id']}"
    client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id})

    def unreadable(session_id: str):
        raise OSError("disk gone")

    with monkeypatch.context() as broken:
        broken.setattr(conversation, "get_session", unreadable)
        held[0]()
    after = client.get(url).json()
    assert after["status"] == "idle" and not after["running"]
    assert messages(client, session["id"])[-1]["content"]["type"] == "error"


def test_a_poll_is_woken_when_a_turn_starts(client, project, provider_id, held):
    from concurrent.futures import ThreadPoolExecutor

    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    waiting = threading.Event()

    class Watched(threading.Condition):
        def wait(self, timeout=None):
            waiting.set()  # still holding the condition: a wake cannot come before the wait
            return super().wait(timeout)

    live._wakeups[session_id] = Watched()
    with ThreadPoolExecutor(max_workers=1) as pool:
        poll = pool.submit(chat.wait_for_messages, session_id, 0, 20)
        assert waiting.wait(10)
        started = time.monotonic()
        client.post(f"/agent/sessions/{session_id}/messages", json={"text": "hi", "provider_id": provider_id})
        assert [m["content"]["text"] for m in poll.result()] == ["hi"]
        assert time.monotonic() - started < 10  # a poll that is not woken sits out its 20 seconds
    held[0]()


def test_errors_and_long_poll(client, project, llm, provider_id):
    session = client.post("/agent/sessions", json={"project": project}).json()
    llm.script[:] = [{"error": "model overloaded", "status": 503}]
    client.post(f"/agent/sessions/{session['id']}/messages", json={"text": "hi", "provider_id": provider_id})
    wait_idle(client, session["id"])
    last = messages(client, session["id"])[-1]["content"]
    assert last["type"] == "error" and "overloaded" in last["text"]
    # Unknown tool names come back to the model as errors, not crashes.
    llm.script[:] = [{"tools": [("make_coffee", {})]}, {"text": "Sorry."}]
    after = messages(client, session["id"])[-1]["seq"]
    client.post(
        f"/agent/sessions/{session['id']}/messages", json={"text": "coffee", "provider_id": provider_id}
    )
    polled = client.get(
        f"/agent/sessions/{session['id']}/messages", params={"after": after, "wait": 10}
    ).json()
    assert polled["messages"] and polled["messages"][0]["seq"] > after
    wait_idle(client, session["id"])
    assert any(
        m["role"] == "tool" and "Unknown tool" in m["content"]["text"]
        for m in messages(client, session["id"])
    )
    # A finished session answers a long poll at once, and reports itself idle:
    # the panel polls again after the last message, and must not be held
    # "Working..." for the whole wait.
    started = time.time()
    polled = client.get(
        f"/agent/sessions/{session['id']}/messages",
        params={"after": messages(client, session["id"])[-1]["seq"], "wait": 20},
    ).json()
    assert time.time() - started < 5
    assert (
        polled["messages"] == []
        and polled["session"]["status"] == "idle"
        and not polled["session"]["running"]
    )
    # A poll already waiting when the run finishes is woken by the status change.
    llm.script[:] = [{"text": "Done."}]
    seq = messages(client, session["id"])[-1]["seq"]
    client.post(
        f"/agent/sessions/{session['id']}/messages", json={"text": "again", "provider_id": provider_id}
    )
    deadline = time.time() + 10  # the run takes well under a second; a stuck poll waits 20
    last = None
    while time.time() < deadline:
        last = client.get(
            f"/agent/sessions/{session['id']}/messages", params={"after": seq, "wait": 20}
        ).json()
        if last["messages"]:
            seq = last["messages"][-1]["seq"]
        if last["session"]["status"] != "running" and not last["session"]["running"]:
            break
    assert time.time() < deadline, "a poll sat out its wait after the run finished"
    assert last["session"]["status"] == "idle"

    # Sessions list, and delete.
    assert any(s["id"] == session["id"] for s in client.get("/agent/sessions").json())
    assert client.delete(f"/agent/sessions/{session['id']}").status_code == 204
    assert client.get(f"/agent/sessions/{session['id']}").status_code == 404


def test_a_turn_keeps_the_limits_of_the_token_that_started_it(client, project, llm, user_id):
    from visiofirm.accounts import tokens

    raw, _ = tokens.create(user_id, "read only", scopes=["read"])
    reader = {"Authorization": f"Bearer {raw}"}
    provider_id = client.post(
        "/agent/providers", json={"name": "Limits", "base_url": llm.base_url, "model": "fake-vision"}
    ).json()["id"]
    session = client.post(
        "/agent/sessions", json={"project": project, "provider_id": provider_id}, headers=reader
    ).json()
    box = [{"label": "car", "bbox": [1, 1, 9, 9], "confidence": 0.9}]
    llm.script[:] = [
        {"tools": [("write_predictions", {"project": project, "image": "c2.png", "predictions": box})]},
        {"text": "done"},
    ]
    sent = client.post(
        f"/agent/sessions/{session['id']}/messages",
        json={"text": "label c2", "provider_id": provider_id},
        headers=reader,
    )
    assert sent.status_code == 202, sent.text
    wait_idle(client, session["id"])
    tool = next(m for m in messages(client, session["id"]) if m["role"] == "tool")
    assert tool["content"]["is_error"], tool
    assert not client.get(f"/projects/{project}/images/c2.png/annotations").json()["predictions"]
