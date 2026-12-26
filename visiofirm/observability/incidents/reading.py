"""Incidents as an administrator reads them."""

from __future__ import annotations

from datetime import datetime

from visiofirm import events
from visiofirm.config import get_settings
from visiofirm.db import incident_lists, incidents
from visiofirm.observability import exporters
from visiofirm.observability.context import REQUESTS
from visiofirm.schemas.incidents import (
    Incident,
    IncidentDetail,
    IncidentEvent,
    IncidentSource,
    IncidentStatus,
    IncidentSummary,
)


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
    return incident_lists.newest(
        incident_lists.Wanted(status, source, since, search, release, project_name), limit
    )


def get_incident(incident_id: str) -> IncidentDetail:
    found = incident_lists.get(incident_id)
    if found.latest is not None:
        found.latest = _with_trace(found.latest)
    return found


def incident_events(incident_id: str, limit: int = 50) -> list[IncidentEvent]:
    return [_with_trace(event) for event in incident_lists.events(incident_id, limit)]


def _with_trace(event: IncidentEvent) -> IncidentEvent:
    """With the address of its trace, where there is a trace and somewhere to look at it."""
    template = get_settings().trace_url
    if template and event.trace_id:
        event.trace_url = template.replace("{trace_id}", event.trace_id)
    return event


def set_status(incident_id: str, status: IncidentStatus) -> IncidentDetail:
    incidents.set_status(incident_id, status)
    events.emit("admin.incident_status", target=incident_id, status=status)
    return get_incident(incident_id)


def summary() -> IncidentSummary:
    requests, server_errors = REQUESTS.last_day()
    found = incident_lists.counts(requests=requests, server_errors=server_errors)
    return IncidentSummary(
        kpis=found.kpis,
        by_status=found.by_status,
        releases=found.releases,
        projects=found.projects,
        exporters=exporters.STATE.model_copy(),
    )
