"""The numbered entries of an assistant's session: its conversation, and what it changed."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence

from sqlalchemy import func, insert, select

from visiofirm.db.engine import atomic, connection, lock_rows, locked, transaction
from visiofirm.db.tables import agent_message, agent_session
from visiofirm.errors import NotFound

BEFORE = "journal"  # an image as it was before the session first changed it
AFTER = "journal_after"  # the tag of what the session left on an image

_STARTS_WITH_IMAGE = re.compile(r'\{"image_id": (\d+)')


def append_entries(session_id: str, role: str, contents: Sequence[Mapping[str, object]]) -> int:
    """Number and store a session's next entries; returns the last number, or 0 without any.

    One writer at a time, so no number is taken twice.
    """
    if not contents:
        return 0
    with atomic(), transaction() as conn:
        if not locked(conn, select(agent_session.c.id).where(agent_session.c.id == session_id)):
            raise NotFound("Agent session not found", session_id=session_id)
        last: int = conn.execute(
            select(func.coalesce(func.max(agent_message.c.seq), 0)).where(
                agent_message.c.session_id == session_id
            )
        ).scalar_one()
        conn.execute(
            insert(agent_message),
            [
                {"session_id": session_id, "seq": seq, "role": role, "content": json.dumps(content)}
                for seq, content in enumerate(contents, last + 1)
            ],
        )
    return last + len(contents)


def hold_session(session_id: str) -> bool:
    """Keep others from writing to a session until the transaction ends; whether there is one."""
    with connection() as conn:
        found = conn.execute(select(agent_session.c.id).where(agent_session.c.id == session_id)).first()
        if found is not None:
            lock_rows(conn, agent_session.c.id, [session_id])
    return found is not None


def images_on_record(session_id: str) -> set[int]:
    """The images with a :data:`BEFORE` in this session; each entry starts with its image's id."""
    with connection() as conn:
        starts = conn.execute(
            select(func.substr(agent_message.c.content, 1, 40)).where(
                agent_message.c.session_id == session_id, agent_message.c.role == BEFORE
            )
        ).scalars()
        return {int(found[1]) for start in starts if (found := _STARTS_WITH_IMAGE.match(start))}


def changes_on_record(session_id: str) -> list[tuple[str, str]]:
    """What a session changed, in order: :data:`BEFORE` or :data:`AFTER`, and the entry as JSON."""
    with connection() as conn:
        rows = conn.execute(
            select(agent_message.c.role, agent_message.c.content)
            .where(agent_message.c.session_id == session_id, agent_message.c.role.in_((BEFORE, AFTER)))
            .order_by(agent_message.c.seq)
        )
        return [(role, content) for role, content in rows]
