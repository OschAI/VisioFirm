"""A destructive call waits for the user's yes, which counts once and for that call alone."""

from __future__ import annotations

import pytest

from tests.assistant.chatting import (
    awaiting_approval,
    call_of,
    just_before_the_claim,
    messages,
    server_gone,
    wait_idle,
)
from visiofirm.agent import chat
from visiofirm.agent.chat import turn


def test_destructive_call_waits_for_approval(client, project, llm, provider_id):
    guess = [{"label": "car", "bbox": [5, 5, 40, 30], "confidence": 0.7}]
    guessed = {"project": project, "image": "c0.png", "predictions": guess}
    client.post("/agent/tools/write_predictions", json={"arguments": guessed})
    session = client.post("/agent/sessions", json={"project": project}).json()
    asked = {"project": project, "images": ["c0.png"], "confirm": True}  # as the model is told to
    llm.script[:] = [{"tools": [("discard_predictions", asked)]}]
    client.post(
        f"/agent/sessions/{session['id']}/messages", json={"text": "discard", "provider_id": provider_id}
    )
    assert wait_idle(client, session["id"])["status"] == "waiting"
    event = messages(client, session["id"])[-1]["content"]
    assert event["type"] == "approval_required" and "would" in (event["preview"] or "").lower()
    # And as data, which the panel describes in words: how many, per class, where.
    data = event["preview_data"]
    assert (
        data["would_delete"] >= 1
        and data["images"] == ["c0.png"]
        and sum(data["by_class"].values()) == data["would_delete"]
    )
    assert client.get(f"/projects/{project}/images/c0.png/annotations").json()["predictions"]  # untouched
    # Sending while waiting is refused.
    assert client.post(f"/agent/sessions/{session['id']}/messages", json={"text": "x"}).status_code == 400
    # Reject: the model is told, nothing is deleted.
    llm.script[:] = [{"text": "Understood, I left them."}]
    client.post(
        f"/agent/sessions/{session['id']}/approvals",
        json={"tool_call_id": event["tool_call_id"], "approve": False, "provider_id": provider_id},
    )
    wait_idle(client, session["id"])
    history = messages(client, session["id"])
    assert any(m["role"] == "tool" and "declined" in m["content"]["text"] for m in history)
    assert client.get(f"/projects/{project}/images/c0.png/annotations").json()["predictions"]
    # Approve: it runs.
    llm.script[:] = [
        {"tools": [("discard_predictions", asked)]},
        {"text": "Discarded."},
    ]
    client.post(
        f"/agent/sessions/{session['id']}/messages",
        json={"text": "really discard", "provider_id": provider_id},
    )
    wait_idle(client, session["id"])
    pending = messages(client, session["id"])[-1]["content"]
    client.post(
        f"/agent/sessions/{session['id']}/approvals",
        json={"tool_call_id": pending["tool_call_id"], "approve": True, "provider_id": provider_id},
    )
    wait_idle(client, session["id"])
    assert not client.get(f"/projects/{project}/images/c0.png/annotations").json()["predictions"]


def test_an_approval_is_answered_once(client, project, llm, provider_id, held, monkeypatch):
    from visiofirm import events

    emitted: list[bool] = []
    emit = events.emit

    def record(name, **fields):
        if name == "agent.approval":
            emitted.append(fields["approved"])
        emit(name, **fields)

    monkeypatch.setattr(events, "emit", record)
    url = awaiting_approval(client, project)
    answer = {"tool_call_id": "call_1", "provider_id": provider_id}
    assert client.post(f"{url}/approvals", json={**answer, "approve": False}).status_code == 202
    # No longer waiting, though the turn has not begun.
    assert client.get(url).json()["status"] == "running"
    assert client.post(f"{url}/approvals", json={**answer, "approve": True}).status_code == 409
    history = client.get(f"{url}/messages").json()["messages"]
    assert [m["content"]["type"] for m in history if m["role"] == "event"] == [
        "approval_required",
        "rejected",
    ]
    assert emitted == [False]
    llm.script[:] = [{"text": "Understood."}]
    held[0]()
    assert client.get(url).json()["status"] == "idle"


@pytest.mark.parametrize("approve", [True, False])
def test_an_approval_is_not_answered_again_after_its_turn(client, project, llm, provider_id, held, approve):
    url = awaiting_approval(client, project)
    answer = {"tool_call_id": "call_1", "provider_id": provider_id}
    llm.script[:] = [{"text": "Understood."}]
    assert client.post(f"{url}/approvals", json={**answer, "approve": approve}).status_code == 202
    held[0]()
    before = client.get(f"{url}/messages").json()
    assert before["session"]["status"] == "idle"
    for again in (True, False):
        assert client.post(f"{url}/approvals", json={**answer, "approve": again}).status_code == 409
    assert client.get(f"{url}/messages").json() == before
    assert len(held) == 1


def test_of_two_answers_at_once_one_counts(client, project, llm, provider_id, held, monkeypatch):
    url = awaiting_approval(client, project)
    answer = {"tool_call_id": "call_1", "provider_id": provider_id}
    llm.script[:] = [{"text": "Understood."}]

    def other_answer() -> None:
        assert client.post(f"{url}/approvals", json={**answer, "approve": False}).status_code == 202
        held[0]()

    just_before_the_claim(monkeypatch, other_answer)
    assert client.post(f"{url}/approvals", json={**answer, "approve": True}).status_code == 409
    history = client.get(f"{url}/messages").json()["messages"]
    assert [m["content"]["type"] for m in history if m["role"] == "event"] == [
        "approval_required",
        "rejected",
    ]
    assert len(held) == 1


@pytest.mark.parametrize("ending", ["stop", "error", "step limit", "server gone", "server gone, then stop"])
def test_an_approved_call_that_never_ran_is_cancelled(
    client, project, llm, provider_id, held, monkeypatch, ending
):
    ran: list[str] = []
    monkeypatch.setattr(turn.tools, "call", lambda ctx, name, *args, **kwargs: ran.append(name))
    url = awaiting_approval(client, project)
    session_id = url.rsplit("/", 1)[1]
    answer = {"tool_call_id": "call_1", "provider_id": provider_id, "approve": True}
    assert client.post(f"{url}/approvals", json=answer).status_code == 202
    if ending.startswith("server gone"):
        server_gone(session_id)  # and its turn with it
    if ending.endswith("stop"):
        assert client.post(f"{url}/stop").json() == {"stopping": True}
    if not ending.startswith("server gone"):
        with monkeypatch.context() as ends:
            if ending == "error":
                ends.setattr(turn.tools, "catalogue", lambda ctx: 1 / 0)
            if ending == "step limit":
                ends.setattr(turn, "MAX_STEPS", 0)
            held[0]()
    llm.script[:] = [{"text": "Hello."}]
    assert client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id}).status_code == 202
    held[1]()
    assert ran == []
    (reply,) = (m["content"] for m in messages(client, session_id) if m["role"] == "tool")
    assert reply["tool_call_id"] == "call_1" and reply["is_error"]
    asked = llm.requests[-1]["messages"]
    assert [m["role"] for m in asked] == ["system", "assistant", "tool", "user"]
    # Its server may have died after running it, so the model is not told that it never ran.
    for told in (reply["text"], asked[2]["content"]):
        assert "No result was recorded" in told and "may have run" in told and "Cancelled" not in told


def test_an_approval_is_for_one_call_whatever_its_id(client, project, provider_id, held, monkeypatch):
    """Conversations already stored may hold the same id twice."""
    from visiofirm.agent.llm import Completion

    ran: list[str] = []
    call_tool = turn.tools.call

    def record(ctx, name, arguments, approved=False):
        if approved:
            ran.append(name)
        return call_tool(ctx, name, arguments, approved=approved)

    monkeypatch.setattr(turn.tools, "call", record)
    first = call_of("call_0") | {"arguments": {"project": project}}
    second = call_of("call_0", "delete_class") | {"arguments": {"project": project, "name": "person"}}
    replies = iter([Completion("", [first]), Completion("", [call_of("other", "no_such_tool"), second])])
    monkeypatch.setattr(turn.llm, "complete", lambda *args: next(replies))
    session_id = client.post("/agent/sessions", json={"project": project}).json()["id"]
    url = f"/agent/sessions/{session_id}"
    client.post(f"{url}/messages", json={"text": "go", "provider_id": provider_id})
    held[0]()
    answer = {"tool_call_id": "call_0", "provider_id": provider_id, "approve": True}
    assert client.post(f"{url}/approvals", json=answer).status_code == 202
    held[1]()
    assert client.get(url).json()["status"] == "waiting" and ran == ["discard_predictions"]
    assert chat.pending_calls(chat.messages(session_id)) == [second]
    assert "person" in client.get(f"/projects/{project}").json()["classes"]


def test_a_call_is_not_approved_before_it_is_asked_about(client, project, provider_id, held):
    """An earlier call of the same id was; this one waits its turn behind another."""
    url = awaiting_approval(client, project)
    session_id = url.rsplit("/", 1)[1]
    chat.append(session_id, "tool", {"tool_call_id": "call_1", "name": "discard_predictions", "text": "done"})
    chat.append(session_id, "assistant", {"text": "", "tool_calls": [call_of("call_2"), call_of("call_1")]})
    chat.append(session_id, "event", {"type": "approval_required", "tool_call_id": "call_2"})
    answer = {"tool_call_id": "call_1", "provider_id": provider_id, "approve": True}
    assert client.post(f"{url}/approvals", json=answer).status_code == 409
    assert not held and client.get(url).json()["status"] == "waiting"


def test_a_cancelled_call_cannot_be_approved(client, project, llm, provider_id, held):
    url = awaiting_approval(client, project)
    server_gone(url.rsplit("/", 1)[1])  # just as it asked
    llm.script[:] = [{"text": "Hello."}]
    assert client.post(f"{url}/messages", json={"text": "hi", "provider_id": provider_id}).status_code == 202
    held[0]()
    before = client.get(f"{url}/messages").json()
    answer = {"tool_call_id": "call_1", "provider_id": provider_id, "approve": True}
    assert client.post(f"{url}/approvals", json=answer).status_code == 409
    assert client.get(f"{url}/messages").json() == before and len(held) == 1


def test_an_answer_that_cannot_start_a_turn_can_be_given_again(client, project, llm, provider_id, refusing):
    url = awaiting_approval(client, project)
    answer = {"tool_call_id": "call_1", "provider_id": provider_id, "approve": False}
    assert client.post(f"{url}/approvals", json=answer).status_code == 500
    after = client.get(url).json()
    assert after["status"] == "waiting" and not after["running"]
    llm.script[:] = [{"text": "Understood."}]
    assert client.post(f"{url}/approvals", json=answer).status_code == 202
    assert wait_idle(client, after["id"])["status"] == "idle"
