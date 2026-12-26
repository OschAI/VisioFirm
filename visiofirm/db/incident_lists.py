"""Incidents as an administrator reads them: lists, one with its events, and how many there are."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, Connection, Select, func, or_, select
from sqlalchemy.engine import RowMapping

from visiofirm.core.days import day_start
from visiofirm.db.engine import connection
from visiofirm.db.tables import incident, incident_event, project, user_session, users
from visiofirm.domain import IncidentSource, IncidentStatus
from visiofirm.errors import NotFound
from visiofirm.schemas.incidents import (
    SPARK_DAYS,
    Crumb,
    Incident,
    IncidentDetail,
    IncidentEvent,
    IncidentKpis,
)


# ----------------------------------------------------------------- incidents
@dataclass(frozen=True, slots=True)
class Wanted:
    """The incidents that fit all of what is given. ``search`` is in the type, message, place, id or a request id."""

    status: IncidentStatus | None = None
    source: IncidentSource | None = None
    since: datetime | None = None
    search: str | None = None
    release: str | None = None
    project_name: str | None = None

    def conditions(self) -> list[ColumnElement[bool]]:
        found: list[ColumnElement[bool]] = []
        if self.status:
            found.append(incident.c.status == self.status)
        if self.source:
            found.append(incident.c.source == self.source)
        if self.since is not None:
            found.append(incident.c.last_seen >= self.since)
        if self.release:
            found.append(incident.c.release == self.release)
        if self.project_name:
            found.append(_in_project(self.project_name))
        if self.search and self.search.strip():
            found.append(_mentions(self.search.strip()))
        return found


def _in_project(folder: str) -> ColumnElement[bool]:
    there = select(incident_event.c.incident_id).join(project, project.c.id == incident_event.c.project_id)
    return incident.c.id.in_(there.where(project.c.folder == folder))


def _mentions(text: str) -> ColumnElement[bool]:
    by_request = select(incident_event.c.incident_id).where(
        incident_event.c.request_id.icontains(text, autoescape=True)
    )
    return or_(
        incident.c.id.icontains(text, autoescape=True),
        incident.c.title.icontains(text, autoescape=True),
        incident.c.message.icontains(text, autoescape=True),
        incident.c.culprit.icontains(text, autoescape=True),
        incident.c.id.in_(by_request),
    )


def newest(wanted: Wanted, limit: int) -> list[Incident]:
    """Those last seen first."""
    chosen = select(incident).order_by(incident.c.last_seen.desc()).limit(limit)
    with connection() as conn:
        rows = conn.execute(chosen.where(*wanted.conditions())).mappings().all()
        return _incidents(conn, rows)


def get(incident_id: str) -> IncidentDetail:
    """With its latest event."""
    with connection() as conn:
        rows = conn.execute(select(incident).where(incident.c.id == incident_id)).mappings().all()
        if not rows:
            raise NotFound("No such incident", incident=incident_id)
        [found] = _incidents(conn, rows)
        latest = _events(conn, incident_id, 1)
    return IncidentDetail(**found.model_dump(), latest=latest[0] if latest else None)


def _incidents(conn: Connection, rows: Sequence[RowMapping]) -> list[Incident]:
    ids = [row["id"] for row in rows]
    daily, people = _daily(conn, ids), _people(conn, ids)
    columns = ("id", "source", "status", "title", "message", "culprit", "release", "count")
    return [
        Incident(
            **{name: row[name] for name in columns},
            first_seen=row["first_seen"],
            last_seen=row["last_seen"],
            people=people.get(row["id"], 0),
            daily=daily[row["id"]],
        )
        for row in rows
    ]


def _daily(conn: Connection, ids: list[str]) -> dict[str, list[int]]:
    first = datetime.now(UTC).date() - timedelta(days=SPARK_DAYS - 1)
    counts: defaultdict[str, list[int]] = defaultdict(lambda: [0] * SPARK_DAYS)
    times = select(incident_event.c.incident_id, incident_event.c.ts).where(
        incident_event.c.incident_id.in_(ids), incident_event.c.ts >= day_start(first, UTC)
    )
    for incident_id, ts in conn.execute(times):
        counts[incident_id][(ts.date() - first).days] += 1
    return counts


def _people(conn: Connection, ids: list[str]) -> dict[str, int]:
    counted = (
        select(incident_event.c.incident_id, func.count(func.distinct(incident_event.c.user_id)))
        .where(incident_event.c.incident_id.in_(ids))
        .group_by(incident_event.c.incident_id)
    )
    return {incident_id: people for incident_id, people in conn.execute(counted)}


# -------------------------------------------------------------------- events
def events(incident_id: str, limit: int) -> list[IncidentEvent]:
    """The events kept of it, the newest first."""
    with connection() as conn:
        if conn.execute(select(incident.c.id).where(incident.c.id == incident_id)).first() is None:
            raise NotFound("No such incident", incident=incident_id)
        return _events(conn, incident_id, limit)


def _events(conn: Connection, incident_id: str, limit: int) -> list[IncidentEvent]:
    by_whom = incident_event.outerjoin(users, users.c.id == incident_event.c.user_id)
    where = by_whom.outerjoin(project, project.c.id == incident_event.c.project_id)
    chosen = (
        select(incident_event, users.c.username, project.c.folder.label("project"))
        .select_from(where)
        .where(incident_event.c.incident_id == incident_id)
        .order_by(incident_event.c.ts.desc(), incident_event.c.id.desc())
        .limit(limit)
    )
    return [_event(row) for row in conn.execute(chosen).mappings()]


def _event(row: RowMapping) -> IncidentEvent:
    return IncidentEvent(
        **{name: row[name] for name in _AS_STORED},
        ts=row["ts"],
        breadcrumbs=[Crumb.model_validate(crumb) for crumb in json.loads(row["breadcrumbs"] or "[]")],
        context=json.loads(row["context"] or "{}"),
        trace_url=None,
    )


_AS_STORED = (
    *("id", "request_id", "username", "project", "route", "method", "status", "duration_ms"),
    *("message", "traceback", "user_agent", "release", "trace_id"),
)


# -------------------------------------------------------------------- counts
@dataclass(frozen=True, slots=True)
class Counts:
    by_status: dict[IncidentStatus, int]
    releases: list[str]  # the one an incident was seen on last first
    projects: list[str]  # that have events
    kpis: IncidentKpis


def open_count() -> int:
    with connection() as conn:
        return _number(conn, select(func.count()).where(incident.c.status == "open"))


def counts(*, requests: int, server_errors: int) -> Counts:
    """With how many requests this process answered in a day, and how many of them with an error."""
    now = datetime.now(UTC)
    with connection() as conn:
        by_status = _by_status(conn)
        releases = select(incident.c.release).group_by(incident.c.release)
        have_events = project.c.id.in_(select(incident_event.c.project_id))
        return Counts(
            by_status=by_status,
            releases=list(conn.scalars(releases.order_by(func.max(incident.c.last_seen).desc()))),
            projects=sorted(conn.scalars(select(project.c.folder).where(have_events).distinct())),
            kpis=IncidentKpis(
                open=by_status["open"],
                **_of_the_day(conn, now),
                **_of_source(conn, "browser", now),
                **_of_source(conn, "job", now),
                requests_24h=requests,
                server_errors_24h=server_errors,
            ),
        )


def _by_status(conn: Connection) -> dict[IncidentStatus, int]:
    found = {status: number for status, number in conn.execute(_STATUSES)}
    return {
        "open": found.get("open", 0),
        "resolved": found.get("resolved", 0),
        "ignored": found.get("ignored", 0),
    }


_STATUSES = select(incident.c.status, func.count()).group_by(incident.c.status)


def _of_the_day(conn: Connection, now: datetime) -> dict[str, int]:
    day, week = now - timedelta(days=1), now - timedelta(days=7)
    new = select(func.count()).where(incident.c.status == "open", incident.c.first_seen >= day)
    people = select(func.count(func.distinct(incident_event.c.user_id))).where(incident_event.c.ts >= day)
    signed_in = func.count(func.distinct(user_session.c.user_id))
    return {
        "new_today": _number(conn, new),
        "events_24h": _number(conn, _events_between(day, now)),
        "events_prev_24h": _number(conn, _events_between(day - timedelta(days=1), day)),
        "people_24h": _number(conn, people),
        "active_users": _number(conn, select(signed_in).where(user_session.c.last_seen_at >= week)),
    }


def _of_source(conn: Connection, source: IncidentSource, now: datetime) -> dict[str, int]:
    from_it = incident.c.source == source
    groups = select(func.count()).where(incident.c.status == "open", from_it)
    return {
        f"{source}_events_24h": _number(conn, _events_between(now - timedelta(days=1), now).where(from_it)),
        f"{source}_groups": _number(conn, groups),
    }


def _events_between(start: datetime, end: datetime) -> Select[int]:
    joined = incident_event.join(incident, incident.c.id == incident_event.c.incident_id)
    return (
        select(func.count())
        .select_from(joined)
        .where(incident_event.c.ts >= start, incident_event.c.ts < end)
    )


def _number(conn: Connection, query: Select[int]) -> int:
    return conn.execute(query).scalar_one()
