"""Wire contracts for incidents: what the admin console, the SDK, the CLI and the agent tools read,
and what a browser reports. Re-exported by :mod:`visiofirm.schemas`."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, JsonValue

from visiofirm.domain import IncidentSource, IncidentStatus
from visiofirm.schemas.base import Schema

SPARK_DAYS = 14


class Crumb(Schema):
    """One thing that happened before an error: an API call, an editor action, a page load."""

    ts: datetime
    kind: Literal["api", "action", "nav"]
    message: str = Field(max_length=300)
    status: int | None = Field(default=None, ge=0, le=999)
    ms: int | None = Field(default=None, ge=0)


class Incident(Schema):
    id: str = Field(description="Stable for the same error in the same place: the start of its fingerprint.")
    source: IncidentSource
    status: IncidentStatus
    title: str = Field(description="The error's type, e.g. sqlalchemy.exc.OperationalError.")
    message: str = Field(description="The latest message, redacted.")
    culprit: str = Field(description="Where it happens: a route, 'job preannotate', 'tool detect', a page.")
    release: str = Field(description="The VisioFirm version it was last seen on.")
    first_seen: datetime
    last_seen: datetime
    count: int = Field(description="Every occurrence, including those past the kept events.")
    people: int = Field(description="Distinct accounts among the kept events.")
    daily: list[int] = Field(description=f"Events per day over the last {SPARK_DAYS} days, oldest first.")


class IncidentEvent(Schema):
    id: int
    ts: datetime
    request_id: str | None
    username: str | None
    project: str | None
    route: str | None
    method: str | None
    status: int | None
    duration_ms: int | None
    message: str
    traceback: str = Field(description="Redacted before it was stored.")
    breadcrumbs: list[Crumb]
    context: dict[str, JsonValue] = Field(
        description="Channel, server, job, tool or page: whatever placed the event."
    )
    user_agent: str | None
    release: str
    trace_id: str | None = Field(description="The OpenTelemetry trace, when tracing is on.")
    trace_url: str | None = Field(description="A link to the trace, when VISIOFIRM_TRACE_URL is set.")


class IncidentDetail(Incident):
    latest: IncidentEvent | None


class IncidentKpis(Schema):
    open: int
    new_today: int = Field(description="Open incidents first seen in the last 24 hours.")
    events_24h: int
    events_prev_24h: int = Field(description="Events in the 24 hours before that.")
    people_24h: int
    active_users: int = Field(description="Accounts signed in during the last seven days.")
    browser_events_24h: int
    browser_groups: int = Field(description="Open browser incidents.")
    job_events_24h: int
    job_groups: int = Field(description="Open job incidents.")
    requests_24h: int = Field(description="Requests this server process answered in the last 24 hours.")
    server_errors_24h: int = Field(description="Of those, answered with a 5xx.")


class Exporters(Schema):
    sentry: bool
    opentelemetry: bool


class IncidentSummary(Schema):
    kpis: IncidentKpis
    by_status: dict[IncidentStatus, int]
    releases: list[str] = Field(description="Releases incidents were seen on, newest first.")
    projects: list[str] = Field(description="Projects that have incident events.")
    exporters: Exporters


class IncidentStatusIn(Schema):
    status: IncidentStatus


class IncidentSettings(Schema):
    retention_days: int = Field(default=90, ge=1, le=3650, description="Incidents not seen for this long go.")
    max_events: int = Field(default=50, ge=1, le=1000, description="Events kept per incident, newest first.")


class IncidentSettingsUpdate(Schema):
    """What to change; a setting left out stays as it is."""

    retention_days: int | None = Field(default=None, ge=1, le=3650)
    max_events: int | None = Field(default=None, ge=1, le=1000)


class GithubIssue(Schema):
    title: str
    body: str = Field(description="Markdown without tokens, e-mails, cache paths or file names.")
    url: str = Field(description="A new-issue link with the title and body filled in.")


class ClientErrorIn(Schema):
    """What a browser reports: an uncaught error, a rejected promise, a failed request or a broken image."""

    kind: Literal["error", "rejection", "http", "image"]
    name: str = Field(max_length=200, description="The error's name, e.g. TypeError.")
    message: str = Field(max_length=2000)
    stack: str | None = Field(default=None, max_length=8000)
    page: str = Field(max_length=500, description="location.pathname of the page.")
    request_id: str | None = Field(
        default=None,
        max_length=64,
        description="A failed request's id: its breadcrumbs join that request's server incident.",
    )
    method: str | None = Field(default=None, max_length=8)
    url: str | None = Field(default=None, max_length=500, description="A failed request's path.")
    status: int | None = Field(default=None, ge=0, le=999)
    breadcrumbs: list[Crumb] = Field(default_factory=list, max_length=20)


class ClientErrorOut(Schema):
    incident: str = Field(description="The incident it was filed under.")


__all__ = [
    "SPARK_DAYS",
    "ClientErrorIn",
    "ClientErrorOut",
    "Crumb",
    "Exporters",
    "GithubIssue",
    "Incident",
    "IncidentDetail",
    "IncidentEvent",
    "IncidentKpis",
    "IncidentSettings",
    "IncidentSettingsUpdate",
    "IncidentSource",
    "IncidentStatus",
    "IncidentStatusIn",
    "IncidentSummary",
]
