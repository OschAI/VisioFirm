"""Incidents and the times they happened, as they are recorded."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import JsonValue
from sqlalchemy import Connection, delete, insert, select, update

from visiofirm.db.engine import transaction
from visiofirm.db.tables import incident, incident_event
from visiofirm.domain import IncidentSource, IncidentStatus
from visiofirm.errors import NotFound
from visiofirm.schemas.incidents import Crumb


@dataclass(frozen=True, slots=True)
class Group:
    """What all the times of an incident have in common, and the latest message."""

    id: str
    source: IncidentSource
    title: str
    message: str
    culprit: str


@dataclass(frozen=True, slots=True)
class Happened:
    """One time it happened, on ``release``."""

    release: str
    traceback: str
    request_id: str | None
    user_id: int | None
    project_id: int | None
    route: str | None
    method: str | None
    status: int | None
    duration_ms: int | None
    user_agent: str | None
    trace_id: str | None
    context: Mapping[str, JsonValue]
    breadcrumbs: list[Crumb]


def add(group: Group, happened: Happened, *, keep: int) -> None:
    """Count it on its incident, new or known, and keep the newest ``keep`` of its events."""
    now = datetime.now(UTC)
    with transaction() as conn:
        _count(conn, group, happened.release, now)
        _add_event(conn, group, happened, now)
        _drop_old_events(conn, group.id, keep)


def _count(conn: Connection, group: Group, release: str, now: datetime) -> None:
    kept = select(incident.c.status, incident.c.release).where(incident.c.id == group.id)
    row = conn.execute(kept).first()
    if row is None:
        first = {"status": "open", "first_seen": now, "last_seen": now, "count": 1, "release": release}
        said = {"title": group.title[:255], "message": group.message, "culprit": group.culprit[:255]}
        conn.execute(insert(incident).values(id=group.id, source=group.source, **_storable(said), **first))
        return
    # Resolved means fixed in the release it was resolved on; seen again on
    # another one, it is back. Ignored stays ignored.
    status = "open" if row.status == "resolved" and row.release != release else row.status
    latest = {"last_seen": now, "message": group.message, "release": release, "status": status}
    conn.execute(
        update(incident)
        .where(incident.c.id == group.id)
        .values(count=incident.c.count + 1, **_storable(latest))
    )


def _add_event(conn: Connection, group: Group, happened: Happened, now: datetime) -> None:
    values: dict[str, object] = {
        "incident_id": group.id,
        "ts": now,
        "message": group.message,
        "release": happened.release,
        "traceback": happened.traceback,
        "request_id": happened.request_id,
        "user_id": happened.user_id,
        "project_id": happened.project_id,
        "route": (happened.route or "")[:255] or None,
        "method": happened.method,
        "status": happened.status,
        "duration_ms": happened.duration_ms,
        "user_agent": (happened.user_agent or "")[:255] or None,
        "trace_id": happened.trace_id,
        "context": json.dumps(dict(happened.context), default=str, ensure_ascii=False),
        "breadcrumbs": _dumped(happened.breadcrumbs),
    }
    conn.execute(insert(incident_event).values(**_storable(values)))


def _storable(values: Mapping[str, object]) -> dict[str, object]:
    """The same, with a ? for each character that a database keeps no text with: a NUL, or half of a pair."""
    return {
        name: value.replace("\0", "?").encode(errors="replace").decode() if isinstance(value, str) else value
        for name, value in values.items()
    }


def _drop_old_events(conn: Connection, incident_id: str, keep: int) -> None:
    stale = (
        select(incident_event.c.id)
        .where(incident_event.c.incident_id == incident_id)
        .order_by(incident_event.c.ts.desc(), incident_event.c.id.desc())
        .offset(keep)
    )
    conn.execute(delete(incident_event).where(incident_event.c.id.in_(stale.scalar_subquery())))


def _dumped(crumbs: Iterable[Crumb]) -> str:
    return json.dumps([crumb.model_dump(mode="json") for crumb in crumbs])


def set_breadcrumbs(request_id: str, user_id: int, crumbs: Iterable[Crumb], *, since: datetime) -> str | None:
    """Give them to the event of a person's request; its incident's id, or ``None`` without such an event."""
    asked = select(incident_event.c.id, incident_event.c.incident_id).where(
        incident_event.c.request_id == request_id,
        incident_event.c.user_id == user_id,
        incident_event.c.ts >= since,
    )
    with transaction() as conn:
        row = conn.execute(asked).first()
        if row is None:
            return None
        event_id = row.id
        incident_id: str = row.incident_id
        conn.execute(
            update(incident_event).where(incident_event.c.id == event_id).values(breadcrumbs=_dumped(crumbs))
        )
        return incident_id


def set_status(incident_id: str, status: IncidentStatus) -> None:
    with transaction() as conn:
        changed = conn.execute(update(incident).where(incident.c.id == incident_id).values(status=status))
    if not changed.rowcount:
        raise NotFound("No such incident", incident=incident_id)


def purge(before: datetime) -> int:
    """Drop the incidents not seen since, and the events before it; how many incidents went."""
    with transaction() as conn:
        conn.execute(delete(incident_event).where(incident_event.c.ts < before))
        return conn.execute(delete(incident).where(incident.c.last_seen < before)).rowcount
