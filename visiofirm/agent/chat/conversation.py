"""The conversations of the assistant: their messages, and waiting for the next one."""

from __future__ import annotations

import uuid
from collections.abc import Mapping

from visiofirm import events
from visiofirm.accounts.access import project_root
from visiofirm.agent.chat import live
from visiofirm.agent.llm import Provider
from visiofirm.core import actor
from visiofirm.core.fields import readable_json, readable_text
from visiofirm.db import agent_journal, agent_sessions
from visiofirm.db.agent_sessions import Message, Role, Session
from visiofirm.db.engine import atomic
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound


class LiveSession(Session):
    running: bool  # its turn is at work on this server


def _live(session: Session) -> LiveSession:
    return LiveSession(**session, running=live.is_running(session["id"]))


def create_session(
    user_id: int,
    *,
    project: str | None = None,
    title: str = "",
    channel: str = "chat",
    provider: Provider | None = None,
    ref: str | None = None,
) -> LiveSession:
    project_id = ProjectRepository.open(project_root(project)).project_id if project else None
    session_id = str(uuid.uuid4())
    agent_sessions.add(
        id=session_id,
        project_id=project_id,
        user_id=user_id,
        title=readable_text(title)[:255],
        channel=channel,
        provider=provider.name if provider else None,
        model=provider.model if provider else None,
        ref=ref,
    )
    events.emit("agent.session_started", project_id=project_id, target=session_id, channel=channel)
    return get_session(session_id)


def get_session(session_id: str, user_id: int | None = None) -> LiveSession:
    """One session. With ``user_id`` it must be theirs, and of a project the caller's token reaches."""
    session = agent_sessions.by_id(session_id)
    if session is None or (user_id is not None and not _is_open_to(user_id, session)):
        raise NotFound("Agent session not found", session_id=session_id)
    return _live(session)


def _is_open_to(user_id: int, session: Session) -> bool:
    reach = actor.current().projects
    return session["user_id"] == user_id and (reach is None or session["project"] in reach)


def list_sessions(user_id: int, *, limit: int = 50) -> list[LiveSession]:
    found = agent_sessions.of_user(user_id, projects=actor.current().projects, limit=limit)
    return [_live(session) for session in found]


def delete_session(session_id: str, user_id: int) -> None:
    get_session(session_id, user_id)
    agent_sessions.remove(session_id)


def append(session_id: str, role: Role, content: Mapping[str, object], *, status: str | None = None) -> int:
    """Store the conversation's next message, and at once the ``status`` it brings; returns its number."""
    with atomic():
        seq = store(session_id, role, content)
        agent_sessions.change(session_id, **({} if status is None else {"status": status}))
    live.wake(session_id)
    return seq


def store(session_id: str, role: Role, content: Mapping[str, object]) -> int:
    """A message as it can be read again, whatever a model, a tool or a person put into it."""
    clean = {key: readable_json(value, agent_sessions.LEVELS) for key, value in content.items()}
    return agent_journal.append_entries(session_id, role, [clean])


def messages(session_id: str, *, after: int = 0) -> list[Message]:
    return agent_sessions.conversation(session_id, after=after)


def set_status(session_id: str, status: str) -> None:
    agent_sessions.change(session_id, status=status)
    live.wake(session_id)


def wait_for_messages(
    session_id: str, after: int, timeout: float, seen: tuple[str, bool] | None = None
) -> list[Message]:
    """New messages, waiting up to ``timeout`` for one.

    ``seen`` is the (status, running) the caller started from. A change in
    either also ends the wait: the reply's last message, the session going
    idle and its worker finishing are three separate moments, and a caller
    that saw the first must not sit out the timeout waiting for a message that
    will never come.
    """
    news = live.news_of(session_id)
    with news:
        found = messages(session_id, after=after)
        if found or timeout <= 0 or (seen is not None and _state(session_id) != seen):
            return found
        news.wait(timeout)
    return messages(session_id, after=after)


def _state(session_id: str) -> tuple[str | None, bool]:
    return agent_sessions.status_of(session_id), live.is_running(session_id)
