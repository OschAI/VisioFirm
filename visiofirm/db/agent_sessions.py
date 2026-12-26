"""The assistant's sessions: each with its conversation, and what it used of a language model."""

from __future__ import annotations

import json
import logging
from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Literal, cast

from pydantic import JsonValue
from sqlalchemy import ColumnElement, Row, Select, delete, func, insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from typing_extensions import TypedDict

from visiofirm.core.fields import readable_json
from visiofirm.db.engine import connection, get_engine, transaction, write_if_free
from visiofirm.db.tables import _now, agent_message, agent_session, llm_usage, project

logger = logging.getLogger(__name__)

Role = Literal["user", "assistant", "tool", "event"]
# The session also stores undo journal rows (services.annotating.journal), which are not conversation.
CONVERSATION: tuple[Role, ...] = ("user", "assistant", "tool", "event")


# A turn is at work, or ends at its next step as somebody stopped it.
AT_WORK = ("running", "stopping")
LEVELS = 80  # of lists and objects in each other, in a message


class Session(TypedDict):
    id: str
    project_id: int | None
    project: str | None  # its folder
    user_id: int
    title: str
    channel: str
    provider: str | None
    model: str | None
    ref: str | None
    status: str
    prompt_tokens: int
    completion_tokens: int
    created_at: str
    updated_at: str


class Call(TypedDict):
    """A tool the model asked to have called."""

    id: str
    name: str
    arguments: dict[str, JsonValue]


class Attached(TypedDict):
    """An upload that came with a message: how many files of each kind, and the first names."""

    upload_id: str
    files: int
    images: int
    videos: int
    scenes: int
    archives: int
    annotation_files: int
    names: list[str]


class Content(TypedDict, total=False):
    """What a message holds; which of these depends on its role."""

    text: str
    upload: Attached
    tool_calls: list[Call]
    tool_call_id: str
    name: str
    is_error: bool
    images: list[str]
    type: str


class Message(TypedDict):
    seq: int
    role: Role
    content: Content
    created_at: str


class Used(TypedDict):
    """The calls to one model, and their tokens."""

    model: str
    prompt_tokens: int
    completion_tokens: int
    calls: int


def add(**values: str | int | None) -> None:
    with transaction() as conn:
        conn.execute(insert(agent_session).values(**values))


def remove(session_id: str) -> None:
    with transaction() as conn:
        conn.execute(delete(agent_session).where(agent_session.c.id == session_id))


def _clock() -> datetime | ColumnElement[datetime]:
    """The time by the clock all servers share: the database's. Those of SQLite are on one machine."""
    if get_engine().dialect.name == "sqlite":
        return _now()
    return func.clock_timestamp(type_=agent_session.c.updated_at.type)


def change(session_id: str, **values: str | None) -> None:
    """Set these columns of a session, which counts as work on it."""
    with transaction() as conn:
        conn.execute(
            update(agent_session)
            .where(agent_session.c.id == session_id)
            .values(updated_at=_clock(), **values)
        )


# After this long without a :func:`beat`, the server of a running turn is taken to be gone.
QUIET = timedelta(seconds=60)


def beat(session_id: str) -> str | None:
    """Tell the other servers that the session's turn is still at work; its status, None when it cannot be read."""
    at_work = (agent_session.c.id == session_id, agent_session.c.status.in_(AT_WORK))
    try:
        write_if_free(update(agent_session).where(*at_work).values(updated_at=_clock()))
        return status_of(session_id)
    except SQLAlchemyError:  # the next one may get through; the turn itself says what is wrong
        logger.warning("Could not tell that session %s is at work", session_id, exc_info=True)
        return None


def _is_quiet() -> ColumnElement[bool]:
    return agent_session.c.updated_at < _clock() - QUIET


def stop(session_id: str) -> bool:
    """Have the session's turn end, whichever server runs it; False when it has none.

    The turn's own server reads that it is to end, and no other starts one until it has. A session whose server is
    gone is free at once.
    """
    at_work = update(agent_session).where(
        agent_session.c.id == session_id, agent_session.c.status.in_(AT_WORK)
    )
    with transaction() as conn:
        if conn.execute(at_work.where(_is_quiet()).values(status="idle", updated_at=_clock())).rowcount:
            return True
        # Without a new time: that is for the turn to give.
        return conn.execute(at_work.values(status="stopping")).rowcount == 1


def _is_at_work(session_id: str) -> bool:
    mine = (agent_session.c.id == session_id, agent_session.c.status.in_(AT_WORK))
    with connection() as conn:
        return conn.execute(select(agent_session.c.id).where(*mine, ~_is_quiet())).first() is not None


def _as_seen(seen: Session) -> tuple[ColumnElement[bool], ...]:
    return (
        agent_session.c.id == seen["id"],
        agent_session.c.status == seen["status"],
        agent_session.c.updated_at == datetime.fromisoformat(seen["updated_at"]),
    )


def free(seen: Session) -> bool:
    """Have a session wait for nothing any more; False when it is no longer as it was seen."""
    with transaction() as conn:
        freed = update(agent_session).where(*_as_seen(seen)).values(status="idle", updated_at=_clock())
        return conn.execute(freed).rowcount == 1


def claim(seen: Session) -> bool:
    """Take a session for a turn, in one step on any number of servers.

    False when it is no longer as it was seen, or a turn of it runs on another server.
    """
    if seen["status"] in AT_WORK and _is_at_work(seen["id"]):
        return False
    with transaction() as conn:
        taken = conn.execute(
            update(agent_session).where(*_as_seen(seen)).values(status="running", updated_at=_clock())
        )
    return taken.rowcount == 1


def take(session_id: str, call_id: str) -> bool:
    """Mark a call that somebody approved as begun, in one step on any number of servers; False when it was."""
    here = agent_message.c.session_id == session_id
    asked = select(func.max(agent_message.c.seq)).where(here, agent_message.c.role == "assistant")
    since = select(agent_message.c.id, agent_message.c.content).where(
        here, agent_message.c.role == "event", agent_message.c.seq > asked.scalar_subquery()
    )
    with transaction() as conn:
        for row in conn.execute(since.order_by(agent_message.c.seq.desc())).all():
            event = json.loads(row.content)
            if event.get("type") != "approved" or event.get("tool_call_id") != call_id:
                continue
            if _BEGUN in event:
                return False
            begun = conn.execute(
                update(agent_message)
                .where(agent_message.c.id == row.id, agent_message.c.content == row.content)
                .values(content=json.dumps({**event, _BEGUN: True}))
            )
            return begun.rowcount == 1
    return False


def rename(session_id: str, title: str) -> None:
    with transaction() as conn:
        conn.execute(update(agent_session).where(agent_session.c.id == session_id).values(title=title))


_SESSIONS: Select[tuple[object, ...]] = select(agent_session, project.c.folder).select_from(
    agent_session.outerjoin(project, project.c.id == agent_session.c.project_id)
)


def by_id(session_id: str) -> Session | None:
    with connection() as conn:
        row = conn.execute(_SESSIONS.where(agent_session.c.id == session_id)).first()
    return None if row is None else _session(row)


def of_user(user_id: int, *, projects: Collection[str] | None, limit: int) -> list[Session]:
    """A user's sessions, the latest first; with ``projects``, those about one of these folders."""
    mine = _SESSIONS.where(agent_session.c.user_id == user_id)
    if projects is not None:
        mine = mine.where(project.c.folder.in_(sorted(projects)))
    with connection() as conn:
        rows = conn.execute(mine.order_by(agent_session.c.updated_at.desc()).limit(limit)).all()
    return [_session(row) for row in rows]


def _session(row: Row[tuple[object, ...]]) -> Session:
    return Session(
        id=row.id,
        project_id=row.project_id,
        project=row.folder,
        user_id=row.user_id,
        title=row.title,
        channel=row.channel,
        provider=row.provider,
        model=row.model,
        ref=row.ref,
        status=row.status,
        prompt_tokens=row.prompt_tokens,
        completion_tokens=row.completion_tokens,
        created_at=row.created_at.isoformat(),
        updated_at=row.updated_at.isoformat(),
    )


def status_of(session_id: str) -> str | None:
    with connection() as conn:
        found: str | None = conn.execute(
            select(agent_session.c.status).where(agent_session.c.id == session_id)
        ).scalar()
    return found


def conversation(session_id: str, *, after: int = 0) -> list[Message]:
    """The messages with a number above ``after``, in order."""
    wanted = (
        select(agent_message.c.seq, agent_message.c.role, agent_message.c.content, agent_message.c.created_at)
        .where(
            agent_message.c.session_id == session_id,
            agent_message.c.seq > after,
            agent_message.c.role.in_(CONVERSATION),
        )
        .order_by(agent_message.c.seq)
    )
    with connection() as conn:
        rows = conn.execute(wanted).all()
    return [
        Message(seq=r.seq, role=r.role, content=_content(r.content), created_at=r.created_at.isoformat())
        for r in rows
    ]


# In a stored yes: the call it was for has been begun. No part of the conversation, so nobody else reads it.
_BEGUN = "begun"


def _content(stored: str) -> Content:
    """A message's content; one stored before :func:`~visiofirm.core.fields.readable_json` cleaned them opens too."""
    held = json.loads(stored)
    held.pop(_BEGUN, None)
    return cast(Content, readable_json(held, LEVELS))


def record_usage(
    session: Session, *, provider: str, model: str, prompt_tokens: int, completion_tokens: int
) -> None:
    """Count one answer of a model for its user, its organisation and its session."""
    organisation = select(project.c.org_id).where(project.c.id == session["project_id"]).scalar_subquery()
    with transaction() as conn:
        conn.execute(
            insert(llm_usage).values(
                user_id=session["user_id"],
                org_id=organisation,
                project_id=session["project_id"],
                session_id=session["id"],
                provider=provider,
                model=model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
        )
        conn.execute(
            update(agent_session)
            .where(agent_session.c.id == session["id"])
            .values(
                prompt_tokens=agent_session.c.prompt_tokens + prompt_tokens,
                completion_tokens=agent_session.c.completion_tokens + completion_tokens,
            )
        )


def usage_since(user_id: int, since: datetime) -> list[Used]:
    """What a user's sessions used, per model."""
    wanted = (
        select(
            llm_usage.c.model,
            func.sum(llm_usage.c.prompt_tokens),
            func.sum(llm_usage.c.completion_tokens),
            func.count(),
        )
        .where(llm_usage.c.user_id == user_id, llm_usage.c.ts >= since)
        .group_by(llm_usage.c.model)
    )
    with connection() as conn:
        rows = conn.execute(wanted).all()
    return [
        Used(model=model, prompt_tokens=int(prompt or 0), completion_tokens=int(completion or 0), calls=calls)
        for model, prompt, completion, calls in rows
    ]
