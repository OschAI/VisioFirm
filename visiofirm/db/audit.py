"""The rows of the audit trail. They are added and read, never changed."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import insert, or_, select

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import audit_event, users


@dataclass(frozen=True, slots=True)
class NewEntry:
    ts: datetime
    org_id: int | None
    project_id: int | None
    user_id: int | None
    actor: str
    session_id: str | None
    action: str
    target: str | None
    details: Mapping[str, object]
    ip: str | None
    channel: str


@dataclass(frozen=True, slots=True)
class AuditEntry:
    id: int
    ts: datetime
    username: str | None
    actor: str
    channel: str
    action: str
    target: str | None
    details: dict[str, object]


def add(entry: NewEntry) -> None:
    with transaction() as conn:
        conn.execute(
            insert(audit_event).values(
                ts=entry.ts,
                org_id=entry.org_id,
                project_id=entry.project_id,
                user_id=entry.user_id,
                actor=entry.actor,
                session_id=entry.session_id,
                action=entry.action,
                target=entry.target,
                details=json.dumps(entry.details, default=str),
                ip=entry.ip,
                channel=entry.channel,
            )
        )


def entries(
    *,
    since: datetime | None = None,
    channel: str | None = None,
    search: str | None = None,
    limit: int = 200,
) -> list[AuditEntry]:
    """The newest entries first, narrowed by time, channel and a free-text match."""
    query = (
        select(audit_event, users.c.username)
        .select_from(audit_event.outerjoin(users, users.c.id == audit_event.c.user_id))
        .order_by(audit_event.c.id.desc())
        .limit(limit)
    )
    if since is not None:
        query = query.where(audit_event.c.ts >= since)
    if channel:
        query = query.where(audit_event.c.channel == channel)
    if search:
        text = search.strip()
        query = query.where(
            or_(
                audit_event.c.action.icontains(text, autoescape=True),
                audit_event.c.target.icontains(text, autoescape=True),
                users.c.username.icontains(text, autoescape=True),
            )
        )
    with connection() as conn:
        rows = conn.execute(query).mappings().all()
    return [
        AuditEntry(
            id=row["id"],
            ts=row["ts"],
            username=row["username"],
            actor=row["actor"],
            channel=row["channel"] or "system",
            action=row["action"],
            target=row["target"],
            details=json.loads(row["details"] or "{}"),
        )
        for row in rows
    ]
