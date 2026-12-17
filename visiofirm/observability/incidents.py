"""Incidents: unexpected errors from the server, jobs, agents and browsers, grouped by where they happen.

An incident is one bug in one place. Its fingerprint hashes the source, the
error's type, where it happened (a route template, a job kind, a tool, a page)
and the frames of VisioFirm's own code with their line numbers left out, so an
upgrade that moves a line keeps the group. Its id is the fingerprint's start,
known before anything is written, so a client is told the id even when the
database is the thing that failed.

Expected refusals (400, 403, 404, 409...) are not incidents. Everything stored
is redacted first (:mod:`visiofirm.observability.redact`); only the newest
``max_events`` occurrences of an incident are kept, for ``retention_days``.
Recording never raises: a failure to record is logged and the caller goes on.
"""

from __future__ import annotations

import hashlib
import json
import logging
import platform
import re
import time
import traceback
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode

from pydantic import JsonValue
from sqlalchemy import Connection, Select, delete, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.routing import BaseRoute, compile_path

import visiofirm
from visiofirm import events, settings_store
from visiofirm.actor import Actor
from visiofirm.config import get_settings
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import (
    as_utc,
    incident,
    incident_event,
    project,
    user_session,
    users,
)
from visiofirm.errors import NotFound
from visiofirm.observability import exporters
from visiofirm.observability.context import REQUESTS, current_request_id
from visiofirm.observability.redact import redact, redact_public
from visiofirm.schemas_incidents import (
    SPARK_DAYS,
    ClientErrorIn,
    Crumb,
    GithubIssue,
    Incident,
    IncidentDetail,
    IncidentEvent,
    IncidentKpis,
    IncidentSettings,
    IncidentSettingsUpdate,
    IncidentSource,
    IncidentStatus,
    IncidentSummary,
)

logger = logging.getLogger(__name__)

SETTINGS_KEY = "incidents"
ISSUES_URL = "https://github.com/OschAI/VisioFirm/issues/new"
PACKAGE_DIR = Path(visiofirm.__file__).resolve().parent
_ID_LENGTH = 12
_MESSAGE_LIMIT = 500
_PURGE_EVERY = 3600.0
_last_purge = 0.0


@dataclass(frozen=True, slots=True)
class Where:
    """What placed one occurrence: the request, who, which project, how long it took."""

    request_id: str | None = None  # the current request's when not given
    user_id: int | None = None
    project_id: int | None = None
    route: str | None = None
    method: str | None = None
    status: int | None = None
    duration_ms: int | None = None
    user_agent: str | None = None
    context: dict[str, JsonValue] = field(default_factory=dict)
    breadcrumbs: list[Crumb] = field(default_factory=list)


# ------------------------------------------------------------------ settings
def policy() -> IncidentSettings:
    stored = settings_store.install_get(SETTINGS_KEY)
    return IncidentSettings.model_validate(stored if isinstance(stored, dict) else {})


def set_policy(changes: IncidentSettingsUpdate) -> IncidentSettings:
    value = policy().model_copy(update=changes.model_dump(exclude_none=True))
    settings_store.install_put(SETTINGS_KEY, value.model_dump())
    return value


# --------------------------------------------------------------- fingerprints
def _type_name(exc: BaseException) -> str:
    kind = type(exc)
    return kind.__qualname__ if kind.__module__ == "builtins" else f"{kind.__module__}.{kind.__qualname__}"


def _own_frames(exc: BaseException) -> list[str]:
    """``visiofirm/api/v1/annotations.py:put_annotations`` for each frame in VisioFirm's code."""
    frames = []
    for frame in traceback.extract_tb(exc.__traceback__):
        path = Path(frame.filename).resolve()
        if path.is_relative_to(PACKAGE_DIR):
            frames.append(f"visiofirm/{path.relative_to(PACKAGE_DIR).as_posix()}:{frame.name}")
    return frames


_VARIABLE = re.compile(r"'[^']*'|\"[^\"]*\"|0x[0-9a-f]+|\d+")


def fingerprint(source: str, title: str, culprit: str, frames: list[str], message: str) -> str:
    """The group's id: the start of a hash of what defines it.

    Without frames of our own, the message's shape (quotes and numbers blanked) stands in.
    """
    parts = [source, title, culprit, *frames]
    if not frames:
        parts.append(_VARIABLE.sub("?", message.lower()))
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:_ID_LENGTH]


def _first_line(text: str) -> str:
    return (text.strip().splitlines() or [""])[0][:_MESSAGE_LIMIT]


# ------------------------------------------------------------------ recording
def record_exception(source: IncidentSource, exc: BaseException, *, culprit: str, where: Where) -> str:
    """Store one occurrence of ``exc`` and return its incident's id."""
    title = _type_name(exc)
    try:
        message = redact(_first_line(str(exc))) or title
        trace = redact("".join(traceback.format_exception(exc)))
        frames = _own_frames(exc)
    except Exception:  # noqa: BLE001 - an exception whose str() fails is still an incident
        logger.exception("Could not describe %s", title)
        message, trace, frames = title, "", []
    return _store(
        fingerprint(source, title, culprit, frames, message), source, title, message, culprit, trace, where
    )


def _store(
    incident_id: str,
    source: IncidentSource,
    title: str,
    message: str,
    culprit: str,
    trace: str,
    where: Where,
) -> str:
    for attempt in (1, 2):
        try:
            with transaction() as conn:
                _upsert(conn, incident_id, source, title, message, culprit)
                _add_event(conn, incident_id, message, trace, where)
            break
        except IntegrityError:
            # Two first occurrences at once: the other inserted it; count this one as a repeat.
            if attempt == 2:
                logger.exception("Could not record incident %s", incident_id)
        except Exception:  # noqa: BLE001 - recording an error must never raise another
            logger.exception("Could not record incident %s", incident_id)
            break
    _purge_now_and_then()
    return incident_id


def _upsert(
    conn: Connection,
    incident_id: str,
    source: str,
    title: str,
    message: str,
    culprit: str,
) -> None:
    now = datetime.now(UTC)
    release = visiofirm.__version__
    row = conn.execute(
        select(incident.c.status, incident.c.release).where(incident.c.id == incident_id)
    ).first()
    if row is None:
        conn.execute(
            insert(incident).values(
                id=incident_id,
                source=source,
                status="open",
                title=title[:255],
                message=message,
                culprit=culprit[:255],
                release=release,
                first_seen=now,
                last_seen=now,
                count=1,
            )
        )
        return
    # Resolved means fixed in the release it was resolved on; seen again on
    # another one, it is back. Ignored stays ignored.
    status = "open" if row.status == "resolved" and row.release != release else row.status
    conn.execute(
        update(incident)
        .where(incident.c.id == incident_id)
        .values(count=incident.c.count + 1, last_seen=now, message=message, release=release, status=status)
    )


def _add_event(conn: Connection, incident_id: str, message: str, trace: str, where: Where) -> None:
    conn.execute(
        insert(incident_event).values(
            incident_id=incident_id,
            ts=datetime.now(UTC),
            request_id=where.request_id or current_request_id(),
            user_id=where.user_id,
            project_id=where.project_id,
            route=(where.route or "")[:255] or None,
            method=where.method,
            status=where.status,
            duration_ms=where.duration_ms,
            message=message,
            traceback=trace,
            breadcrumbs=json.dumps([c.model_dump(mode="json") for c in where.breadcrumbs]),
            context=json.dumps({**_server(), **where.context}, default=str),
            user_agent=(where.user_agent or "")[:255] or None,
            release=visiofirm.__version__,
            trace_id=exporters.current_trace_id(),
        )
    )
    keep = policy().max_events
    stale = (
        select(incident_event.c.id)
        .where(incident_event.c.incident_id == incident_id)
        .order_by(incident_event.c.ts.desc(), incident_event.c.id.desc())
        .offset(keep)
    )
    conn.execute(delete(incident_event).where(incident_event.c.id.in_(stale.scalar_subquery())))


def _server() -> dict[str, JsonValue]:
    """The machine's shape, not its name: a host name can be a person's."""
    database = get_settings().database_kind
    return {"server": f"Python {platform.python_version()} · {database} · {platform.system()}"}


def purge() -> int:
    """Drop incidents not seen within the retention window, and older events; returns incidents dropped."""
    cutoff = datetime.now(UTC) - timedelta(days=policy().retention_days)
    with transaction() as conn:
        conn.execute(delete(incident_event).where(incident_event.c.ts < cutoff))
        gone = conn.execute(delete(incident).where(incident.c.last_seen < cutoff)).rowcount
    return gone or 0


def _purge_now_and_then() -> None:
    global _last_purge
    if time.monotonic() - _last_purge < _PURGE_EVERY:
        return
    _last_purge = time.monotonic()
    try:
        purge()
    except Exception:  # noqa: BLE001 - housekeeping, retried within the hour
        logger.exception("Could not purge old incidents")


# ------------------------------------------------------------ from a request
@lru_cache(maxsize=4)
def _templates(app: Starlette) -> tuple[tuple[BaseRoute, re.Pattern[str], frozenset[str], str], ...]:
    """Every route with its full template: FastAPI keeps included routers nested, without their prefix."""
    found = []
    for top in app.router.routes:
        nested = getattr(top, "effective_route_contexts", None)
        pairs = (
            [(c.original_route, c.path_format) for c in nested()]
            if nested
            else [(top, getattr(top, "path", ""))]
        )
        for route, template in pairs:
            if template:
                regex = compile_path(template)[0]
                found.append((route, regex, frozenset(getattr(route, "methods", None) or ()), template))
    return tuple(found)


def route_template(request: Request, path: str | None = None, method: str = "GET") -> str:
    """The route a path matches, e.g. ``/api/v1/projects/{name}/images/{filename}``; ``(unmatched)`` if none.

    Without ``path``, the route that served ``request``.
    """
    templates = _templates(request.app)
    served = request.scope.get("route") if path is None else None
    if served is not None:
        for route, _, _, template in templates:
            if route is served:
                return template
    path = path or request.scope.get("path", "")
    for _, regex, methods, template in templates:
        if regex.match(path) and (not methods or method in methods):
            return template
    return "(unmatched)"


def _project_id(folder: object) -> int | None:
    if not isinstance(folder, str):
        return None
    with connection() as conn:
        return conn.execute(select(project.c.id).where(project.c.folder == folder)).scalar_one_or_none()


def where_from_request(request: Request, status: int) -> Where:
    """Who, which project and how long, for an error answered to ``request``."""
    state = request.scope.get("state", {})
    started = state.get("started")
    actor = state.get("actor")
    who = actor if isinstance(actor, Actor) else None
    try:
        project_id = _project_id(request.scope.get("path_params", {}).get("name"))
    except Exception:  # noqa: BLE001 - the database may be what failed
        project_id = None
    return Where(
        request_id=state.get("request_id") or current_request_id(),
        user_id=who.user_id if who else None,
        project_id=project_id,
        route=route_template(request),
        method=request.method,
        status=status,
        duration_ms=round((time.perf_counter() - started) * 1000) if started else None,
        user_agent=request.headers.get("user-agent"),
        context={"channel": who.channel} if who else {},
    )


# --------------------------------------------------------- browser reports
_FRAME = re.compile(
    r"(?:at\s+(?:(?P<fn>[^\s(]+)\s+\()?|(?P<ffn>[^@\s]*)@)(?P<url>[a-z]+://[^\s)]+?|/[^\s)]+?):\d+:\d+\)?"
)
_ORIGIN = re.compile(r"[a-z]+://[^/\s]+")


def _browser_frames(stack: str) -> list[str]:
    """``annotationCore.js:drawBox`` for each frame in VisioFirm's own scripts."""
    frames = []
    for match in _FRAME.finditer(stack):
        url = _ORIGIN.sub("", match.group("url"))
        if url.startswith("/static/js/"):
            frames.append(f"{url.rsplit('/', 1)[-1]}:{match.group('fn') or match.group('ffn') or '?'}")
    return frames[:8]


def attach_breadcrumbs(request_id: str, user_id: int, crumbs: list[Crumb]) -> str | None:
    """Give a server event the browser's breadcrumbs; its incident's id, or None when there is no such event."""
    since = datetime.now(UTC) - timedelta(hours=1)
    with transaction() as conn:
        row = conn.execute(
            select(incident_event.c.id, incident_event.c.incident_id).where(
                incident_event.c.request_id == request_id,
                incident_event.c.user_id == user_id,
                incident_event.c.ts >= since,
            )
        ).first()
        if row is None:
            return None
        conn.execute(
            update(incident_event)
            .where(incident_event.c.id == row.id)
            .values(breadcrumbs=json.dumps([_redacted(c).model_dump(mode="json") for c in crumbs]))
        )
    return row.incident_id


def _redacted(crumb: Crumb) -> Crumb:
    return crumb.model_copy(update={"message": redact(crumb.message)})


def record_browser(report: ClientErrorIn, request: Request, user_id: int) -> str:
    """Store what a browser reported, under a ``browser`` incident."""
    crumbs = [_redacted(c) for c in report.breadcrumbs]
    page = route_template(request, report.page)
    if report.kind == "http":
        # A 5xx with no incident of the server's own: a proxy or a gateway answered.
        target = route_template(request, report.url or "", report.method or "GET")
        title, culprit = f"HTTP {report.status}", f"{report.method or 'GET'} {target}"
        frames: list[str] = []
    else:
        title, culprit = report.name or "Error", f"page {page}"
        frames = _browser_frames(report.stack or "")
    message = redact(_first_line(report.message)) or title
    stack = redact(_ORIGIN.sub("", report.stack or ""))
    incident_id = fingerprint("browser", title, culprit, frames, message)
    where = Where(
        request_id=report.request_id or current_request_id(),
        user_id=user_id,
        route=page,
        method=report.method,
        status=report.status,
        user_agent=request.headers.get("user-agent"),
        context={"kind": report.kind, "page": page},
        breadcrumbs=crumbs,
    )
    logger.error("browser %s: %s on %s", title, message, culprit)
    return _store(incident_id, "browser", title, message, culprit, stack, where)


# ---------------------------------------------------------------------- reads
def _daily(conn: Connection, ids: list[str]) -> dict[str, list[int]]:
    today = datetime.now(UTC).date()
    first = today - timedelta(days=SPARK_DAYS - 1)
    start = datetime(first.year, first.month, first.day, tzinfo=UTC)
    counts: dict[str, list[int]] = {i: [0] * SPARK_DAYS for i in ids}
    rows = conn.execute(
        select(incident_event.c.incident_id, incident_event.c.ts).where(
            incident_event.c.incident_id.in_(ids), incident_event.c.ts >= start
        )
    )
    for incident_id, ts in rows:
        counts[incident_id][(as_utc(ts).date() - first).days] += 1
    return counts


def _people(conn: Connection, ids: list[str]) -> dict[str, int]:
    return dict(
        conn.execute(
            select(incident_event.c.incident_id, func.count(func.distinct(incident_event.c.user_id)))
            .where(incident_event.c.incident_id.in_(ids))
            .group_by(incident_event.c.incident_id)
        ).all()
    )


def _incidents(conn: Connection, query: Select) -> list[Incident]:
    rows = conn.execute(query).mappings().all()
    ids = [r["id"] for r in rows]
    daily, people = _daily(conn, ids), _people(conn, ids)
    return [
        Incident(
            id=r["id"],
            source=r["source"],
            status=r["status"],
            title=r["title"],
            message=r["message"],
            culprit=r["culprit"],
            release=r["release"],
            first_seen=as_utc(r["first_seen"]),
            last_seen=as_utc(r["last_seen"]),
            count=r["count"],
            people=people.get(r["id"], 0),
            daily=daily[r["id"]],
        )
        for r in rows
    ]


def list_incidents(
    *,
    status: IncidentStatus | None = None,
    source: IncidentSource | None = None,
    since: datetime | None = None,
    search: str | None = None,
    release: str | None = None,
    project_name: str | None = None,
    limit: int = 200,
) -> list[Incident]:
    """Newest first. ``search`` matches the type, message, place, id or a request id."""
    query = select(incident).order_by(incident.c.last_seen.desc()).limit(limit)
    if status:
        query = query.where(incident.c.status == status)
    if source:
        query = query.where(incident.c.source == source)
    if since is not None:
        # SQLite drops the zone: compare in UTC, as the times were stored.
        since = since.astimezone(UTC) if since.tzinfo else since.replace(tzinfo=UTC)
        query = query.where(incident.c.last_seen >= since)
    if release:
        query = query.where(incident.c.release == release)
    if project_name:
        in_project = (
            select(incident_event.c.incident_id)
            .join(project, project.c.id == incident_event.c.project_id)
            .where(project.c.folder == project_name)
        )
        query = query.where(incident.c.id.in_(in_project))
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        by_request = select(incident_event.c.incident_id).where(incident_event.c.request_id.ilike(pattern))
        query = query.where(
            or_(
                incident.c.id.ilike(pattern),
                incident.c.title.ilike(pattern),
                incident.c.message.ilike(pattern),
                incident.c.culprit.ilike(pattern),
                incident.c.id.in_(by_request),
            )
        )
    with connection() as conn:
        return _incidents(conn, query)


def _event_query() -> Select:
    return select(incident_event, users.c.username, project.c.folder.label("project")).select_from(
        incident_event.outerjoin(users, users.c.id == incident_event.c.user_id).outerjoin(
            project, project.c.id == incident_event.c.project_id
        )
    )


def _event(row: dict[str, object]) -> IncidentEvent:
    template = get_settings().trace_url
    trace_id = row["trace_id"]
    return IncidentEvent(
        id=row["id"],
        ts=as_utc(row["ts"]),
        request_id=row["request_id"],
        username=row["username"],
        project=row["project"],
        route=row["route"],
        method=row["method"],
        status=row["status"],
        duration_ms=row["duration_ms"],
        message=row["message"],
        traceback=row["traceback"],
        breadcrumbs=[Crumb.model_validate(c) for c in json.loads(row["breadcrumbs"] or "[]")],
        context=json.loads(row["context"] or "{}"),
        user_agent=row["user_agent"],
        release=row["release"],
        trace_id=trace_id,
        trace_url=template.replace("{trace_id}", trace_id) if template and trace_id else None,
    )


def _events(conn: Connection, incident_id: str, limit: int) -> list[IncidentEvent]:
    """An incident's kept events, newest first."""
    rows = conn.execute(
        _event_query()
        .where(incident_event.c.incident_id == incident_id)
        .order_by(incident_event.c.ts.desc(), incident_event.c.id.desc())
        .limit(limit)
    ).mappings()
    return [_event(dict(r)) for r in rows]


def get_incident(incident_id: str) -> IncidentDetail:
    with connection() as conn:
        found = _incidents(conn, select(incident).where(incident.c.id == incident_id))
        if not found:
            raise NotFound("No such incident", incident=incident_id)
        latest = _events(conn, incident_id, 1)
    return IncidentDetail(**found[0].model_dump(), latest=latest[0] if latest else None)


def incident_events(incident_id: str, limit: int = 50) -> list[IncidentEvent]:
    with connection() as conn:
        if conn.execute(select(incident.c.id).where(incident.c.id == incident_id)).first() is None:
            raise NotFound("No such incident", incident=incident_id)
        return _events(conn, incident_id, limit)


def set_status(incident_id: str, status: IncidentStatus) -> IncidentDetail:
    with transaction() as conn:
        changed = conn.execute(
            update(incident).where(incident.c.id == incident_id).values(status=status)
        ).rowcount
    if not changed:
        raise NotFound("No such incident", incident=incident_id)
    events.emit("admin.incident_status", target=incident_id, status=status)
    return get_incident(incident_id)


def open_count() -> int:
    with connection() as conn:
        return conn.execute(select(func.count()).where(incident.c.status == "open")).scalar_one()


def summary() -> IncidentSummary:
    now = datetime.now(UTC)
    day, two_days = now - timedelta(days=1), now - timedelta(days=2)
    joined = incident_event.join(incident, incident.c.id == incident_event.c.incident_id)

    def events_since(start: datetime, end: datetime = now, source: str | None = None) -> Select:
        query = (
            select(func.count())
            .select_from(joined)
            .where(incident_event.c.ts >= start, incident_event.c.ts < end)
        )
        return query.where(incident.c.source == source) if source else query

    def open_of(source: str) -> Select:
        return select(func.count()).where(incident.c.status == "open", incident.c.source == source)

    with connection() as conn:

        def count(query: Select) -> int:
            return conn.execute(query).scalar_one()

        by_status = defaultdict(
            int, conn.execute(select(incident.c.status, func.count()).group_by(incident.c.status)).all()
        )
        releases = [
            r
            for (r,) in conn.execute(
                select(incident.c.release)
                .group_by(incident.c.release)
                .order_by(func.max(incident.c.last_seen).desc())
            )
        ]
        projects = sorted(
            name
            for (name,) in conn.execute(
                select(project.c.folder)
                .where(project.c.id.in_(select(incident_event.c.project_id)))
                .distinct()
            )
        )
        requests, errors = REQUESTS.last_day()
        kpis = IncidentKpis(
            open=by_status["open"],
            new_today=count(
                select(func.count()).where(incident.c.status == "open", incident.c.first_seen >= day)
            ),
            events_24h=count(events_since(day)),
            events_prev_24h=count(events_since(two_days, day)),
            people_24h=count(
                select(func.count(func.distinct(incident_event.c.user_id))).where(incident_event.c.ts >= day)
            ),
            active_users=count(
                select(func.count(func.distinct(user_session.c.user_id))).where(
                    user_session.c.last_seen_at >= now - timedelta(days=7)
                )
            ),
            browser_events_24h=count(events_since(day, source="browser")),
            browser_groups=count(open_of("browser")),
            job_events_24h=count(events_since(day, source="job")),
            job_groups=count(open_of("job")),
            requests_24h=requests,
            server_errors_24h=errors,
        )
    return IncidentSummary(
        kpis=kpis,
        by_status={s: by_status[s] for s in ("open", "resolved", "ignored")},
        releases=releases,
        projects=projects,
        exporters=exporters.STATE.model_copy(),
    )


# --------------------------------------------------------------- hand-outs
def github_issue(incident_id: str) -> GithubIssue:
    """A bug report without tokens, e-mails, cache paths or file names, and a link that opens it on GitHub."""
    found = get_incident(incident_id)
    cache = get_settings().cache_dir

    def public(text: str) -> str:
        return redact_public(text, cache)

    latest = found.latest
    lines = [
        "### What happened",
        "",
        f"`{found.title}` in `{public(found.culprit)}` ({found.source}).",
        "",
        f"> {public(found.message)}",
        "",
        f"- VisioFirm {found.release}" + (f" · {latest.context.get('server')}" if latest else ""),
        f"- Seen {found.count} times, first {found.first_seen:%Y-%m-%d}, last {found.last_seen:%Y-%m-%d}",
        f"- Incident `{found.id}`",
    ]
    if latest and latest.traceback:
        lines += [
            "",
            "<details><summary>Traceback</summary>",
            "",
            "```",
            public(latest.traceback),
            "```",
            "</details>",
        ]
    if latest and latest.breadcrumbs:
        lines += ["", "### Before it", "", "```"]
        lines += [f"{c.ts:%H:%M:%S} {c.kind:6} {public(c.message)}" for c in latest.breadcrumbs]
        lines += ["```"]
    title = public(f"{found.title}: {found.message}")[:120]
    body = "\n".join(lines)
    # Browsers and GitHub refuse very long addresses; the page shows the whole body to copy.
    return GithubIssue(
        title=title, body=body, url=f"{ISSUES_URL}?{urlencode({'title': title, 'body': body[:6000]})}"
    )
