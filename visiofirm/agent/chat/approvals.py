"""The calls of the assistant that wait: for their turn, or for the user's yes."""

from __future__ import annotations

from typing import Literal

from visiofirm.agent import tools
from visiofirm.agent.chat import conversation
from visiofirm.agent.chat.conversation import LiveSession
from visiofirm.core import actor
from visiofirm.db.agent_sessions import Call, Message, Session
from visiofirm.errors import AuthorizationFailed, Conflict, NotFound

Decision = Literal["approved", "rejected"]
_ASKED = "approval_required"


def _latest(history: list[Message]) -> list[Message]:
    """The last assistant message and all after it: an id may name another call further back."""
    for index in reversed(range(len(history))):
        if history[index]["role"] == "assistant":
            return history[index:]
    return []


def pending_calls(history: list[Message]) -> list[Call]:
    """Tool calls of the last assistant message that have no result yet."""
    latest = _latest(history)
    if not latest:
        return []
    answered = {m["content"].get("tool_call_id") for m in latest if m["role"] == "tool"}
    return [c for c in latest[0]["content"].get("tool_calls") or [] if c["id"] not in answered]


def decision_for(history: list[Message], call_id: str) -> Decision | None:
    """What the user answered about a call of the last assistant message."""
    for message in reversed(_latest(history)):
        content = message["content"]
        if message["role"] != "event" or content.get("tool_call_id") != call_id:
            continue
        if content.get("type") == "approved":
            return "approved"
        if content.get("type") == "rejected":
            return "rejected"
    return None


def question(ctx: tools.ToolContext, call: Call) -> dict[str, object]:
    """What the user is asked about a call, with what it would change, which may take long to work out."""
    preview = preview_data = None
    dry = tools.preview(ctx, call["name"], {**call["arguments"]})
    if dry is not None:
        preview = dry.as_text()
        # The same, as data, for the panel to describe in words.
        preview_data = dry.data if isinstance(dry.data, dict) else None
    return {
        "type": _ASKED,
        "tool_call_id": call["id"],
        "name": call["name"],
        "arguments": call["arguments"],
        "preview": preview,
        "preview_data": preview_data,
        "by_rule": tools.ruled(ctx, tools.find(call["name"], ctx)) == "approve",
    }


def waits(session: Session) -> bool:
    """Whether the session waits for an answer that can still be given: its call has no result yet."""
    if session["status"] != "waiting":
        return False
    latest = _latest(conversation.messages(session["id"]))
    asked = [m["content"].get("tool_call_id") for m in latest if m["content"].get("type") == _ASKED]
    return bool(asked) and any(call["id"] == asked[-1] for call in pending_calls(latest))


def shown(session: LiveSession) -> LiveSession:
    """The session as its person sees it: one that waits for an answer nobody can give is free for a message."""
    if session["status"] != "waiting" or waits(session):
        return session
    return LiveSession(**{**session, "status": "idle"})


def require_person() -> None:
    """Refuse an answer that does not come from a person: a question is there because no agent may decide it."""
    if not actor.current().is_person:
        raise AuthorizationFailed(
            "Only the person of this conversation can approve or reject: signed in, or with a personal token"
        )
    actor.require_scope("write")


def lapse() -> bool:
    """Whether what waits is dropped when the caller goes on: in a service account's conversation nobody can answer."""
    return actor.current().is_service


def require_open(session_id: str, call_id: str, status: str) -> None:
    """Refuse an answer to what was not asked, or is already answered or cancelled.

    ``status`` is the one the session had when the answer came.
    """
    history = conversation.messages(session_id)
    asked = [m for m in history if _asks_about(m, call_id)]
    if not asked:
        raise NotFound("No approval is pending for that call", tool_call_id=call_id)
    pending = asked[-1] in _latest(history) and any(call["id"] == call_id for call in pending_calls(history))
    # An answer whose turn could not start is stored, but the session still waits for it.
    heard = decision_for(history, call_id) and status != "waiting"
    if not pending or heard:
        raise Conflict("That approval is already answered or cancelled", tool_call_id=call_id)


def _asks_about(message: Message, call_id: str) -> bool:
    content = message["content"]
    return (
        message["role"] == "event"
        and content.get("type") == _ASKED
        and content.get("tool_call_id") == call_id
    )
