"""Steps of the tests that talk with the assistant; the model is :class:`tests.fake_llm.FakeLLM`."""

from __future__ import annotations

import time

from visiofirm.agent import chat
from visiofirm.agent.chat import conversation, live


def wait_idle(client, session_id: str, timeout: float = 20) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        session = client.get(f"/agent/sessions/{session_id}").json()
        # The status settles just before the worker lets go of the session.
        if session["status"] in ("idle", "waiting") and not session["running"]:
            return session
        time.sleep(0.05)
    raise AssertionError("agent did not settle")


def messages(client, session_id: str) -> list[dict]:
    return client.get(f"/agent/sessions/{session_id}/messages").json()["messages"]


def awaiting_approval(client, project) -> str:
    """The address of a session that asks whether call_1 may run."""
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    call = {"id": "call_1", "name": "discard_predictions", "arguments": {"project": project}}
    chat.append(session_id, "assistant", {"text": "", "tool_calls": [call]})
    chat.append(session_id, "event", {"type": "approval_required", "tool_call_id": "call_1"})
    conversation.set_status(session_id, "waiting")
    return f"/agent/sessions/{session_id}"


def call_of(call_id: str, name: str = "discard_predictions") -> dict:
    return {"id": call_id, "name": name, "arguments": {}}


def just_before_the_claim(monkeypatch, happens) -> None:
    """The next request finds that ``happens`` came between its reads and its claim of the session."""
    claimed = live.claimed

    def late(session_id: str):
        monkeypatch.setattr(live, "claimed", claimed)
        happens()
        return claimed(session_id)

    monkeypatch.setattr(live, "claimed", late)


def server_gone(session_id: str) -> None:
    """The server of the session's turn ended some time ago, so nothing tells any more that it is at work."""
    from datetime import timedelta

    from sqlalchemy import update

    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import _now, agent_session

    live._running.pop(session_id, None)
    with transaction() as conn:
        conn.execute(
            update(agent_session)
            .where(agent_session.c.id == session_id)
            .values(status="running", updated_at=_now() - timedelta(minutes=5))
        )


def say(client, llm, provider_id: int, project: str, *replies: dict) -> tuple[str, list[dict]]:
    """A new conversation in which the model answers ``replies``: its id, and what it holds afterwards."""
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    llm.script[:] = replies
    body = {"text": "go", "provider_id": provider_id}
    assert client.post(f"/agent/sessions/{session_id}/messages", json=body).status_code == 202
    wait_idle(client, session_id)
    return session_id, messages(client, session_id)
