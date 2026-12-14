"""The audit trail: who changed who may do what, and through which door.

An append-only table fed by the event bus. Only actions an administrator
answers for are kept -- invitations, memberships, sign-ups, disabled accounts,
administrators, tokens, install policy, projects moved or deleted -- not every
saved box, which the dataset history already records.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import insert, or_, select

from visiofirm import events
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import as_utc, audit_event, users

AUDITED = (
    "invitation.*",
    "member.*",
    "org.*",
    "user.*",
    "token.*",
    "admin.*",
    "settings.*",
    "project.transferred",
    "project.deleted",
    "project.archived",
    "project.unarchived",
)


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


def record(event: events.Event) -> None:
    with transaction() as conn:
        conn.execute(
            insert(audit_event).values(
                ts=event.ts,
                org_id=event.org_id,
                project_id=event.project_id,
                user_id=event.user_id,
                actor=event.actor,
                session_id=event.session_id,
                action=event.action,
                target=event.target,
                details=json.dumps(event.details, default=str),
                ip=event.ip,
                channel=event.channel,
            )
        )


_installed = False


def install() -> None:
    """Subscribe the trail to the bus, once per process."""
    global _installed
    if _installed:
        return
    for pattern in AUDITED:
        events.subscribe(pattern, record)
    _installed = True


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
        pattern = f"%{search.strip()}%"
        query = query.where(
            or_(
                audit_event.c.action.ilike(pattern),
                audit_event.c.target.ilike(pattern),
                users.c.username.ilike(pattern),
            )
        )
    with connection() as conn:
        rows = conn.execute(query).mappings().all()
    return [
        AuditEntry(
            id=row["id"],
            ts=as_utc(row["ts"]),
            username=row["username"],
            actor=row["actor"],
            channel=row["channel"] or "system",
            action=row["action"],
            target=row["target"],
            details=json.loads(row["details"] or "{}"),
        )
        for row in rows
    ]
