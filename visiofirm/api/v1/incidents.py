"""Incidents: the admin console's section, and the door browsers report their errors through.

``/admin/incidents`` is for install administrators only, like the rest of
``/admin``. ``POST /client-errors`` takes any signed-in session's report, at
most ten a minute per account.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, status
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from visiofirm.api.deps import CurrentUser
from visiofirm.api.errors import refusals
from visiofirm.api.v1.admin import admin_only
from visiofirm.config import get_settings
from visiofirm.errors import QuotaExceeded
from visiofirm.observability import bundle
from visiofirm.observability.incidents import browser, github, policy, reading, recording
from visiofirm.schemas.incidents import (
    ClientErrorIn,
    ClientErrorOut,
    GithubIssue,
    Incident,
    IncidentDetail,
    IncidentEvent,
    IncidentSettings,
    IncidentSettingsUpdate,
    IncidentSource,
    IncidentStatus,
    IncidentStatusIn,
    IncidentSummary,
)

admin_router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(admin_only)])
router = APIRouter(tags=["incidents"])

REPORTS_PER_MINUTE = 10


# ------------------------------------------------------------------- admin
@admin_router.get("/incidents", response_model=list[Incident], summary="Incidents, most recently seen first")
def list_incidents(
    status_: IncidentStatus | None = Query(default=None, alias="status"),
    source: IncidentSource | None = None,
    since: datetime | None = Query(default=None, description="Only those seen since then (ISO 8601)."),
    q: str | None = Query(
        default=None, description="Match the type, message, place, incident or request id."
    ),
    release: str | None = None,
    project: str | None = Query(default=None, description="Only those with an event in this project."),
    limit: int = Query(default=200, ge=1, le=1000),
) -> list[Incident]:
    return reading.list_incidents(
        status=status_,
        source=source,
        since=since,
        search=q,
        release=release,
        project_name=project,
        limit=limit,
    )


@admin_router.get(
    "/incidents/summary",
    response_model=IncidentSummary,
    summary="Counts for the Incidents page: open, events, people, browser and job errors, error rate",
)
def incidents_summary() -> IncidentSummary:
    return reading.summary()


@admin_router.get(
    "/incidents/settings", response_model=IncidentSettings, summary="How long incidents are kept"
)
def incidents_settings() -> IncidentSettings:
    return policy.policy()


@admin_router.put(
    "/incidents/settings", response_model=IncidentSettings, summary="Change how long incidents are kept"
)
def put_incidents_settings(body: IncidentSettingsUpdate) -> IncidentSettings:
    settings = policy.set_policy(body)
    recording.purge()
    return settings


@admin_router.get(
    "/incidents/{incident_id}", response_model=IncidentDetail, summary="One incident and its latest event"
)
def get_incident(incident_id: str) -> IncidentDetail:
    return reading.get_incident(incident_id)


@admin_router.get(
    "/incidents/{incident_id}/events", response_model=list[IncidentEvent], summary="An incident's kept events"
)
def incident_events(incident_id: str, limit: int = Query(default=50, ge=1, le=1000)) -> list[IncidentEvent]:
    return reading.incident_events(incident_id, limit)


@admin_router.patch(
    "/incidents/{incident_id}", response_model=IncidentDetail, summary="Resolve, ignore or reopen an incident"
)
def set_incident_status(incident_id: str, body: IncidentStatusIn) -> IncidentDetail:
    return reading.set_status(incident_id, body.status)


@admin_router.get(
    "/incidents/{incident_id}/github-issue",
    response_model=GithubIssue,
    summary="A redacted bug report for GitHub: no tokens, e-mails, cache paths or file names",
)
def github_issue(incident_id: str) -> GithubIssue:
    return github.github_issue(incident_id)


@admin_router.get(
    "/support-bundle",
    response_class=FileResponse,
    summary="A redacted zip of versions, settings, open incidents and logs, to attach to a bug report",
)
def support_bundle(background: BackgroundTasks) -> FileResponse:
    settings = get_settings()
    name = bundle.default_name()
    path = bundle.write(settings.tmp_dir / name, settings)
    background.add_task(path.unlink, missing_ok=True)
    return FileResponse(path, media_type="application/zip", filename=name)


# --------------------------------------------------------------- browsers
class _RateLimit:
    """At most ``limit`` calls a minute per key, in this process."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._lock = threading.Lock()
        self._calls: defaultdict[int, deque[float]] = defaultdict(deque)

    def allow(self, key: int) -> bool:
        now = time.monotonic()
        with self._lock:
            calls = self._calls[key]
            while calls and now - calls[0] > 60:
                calls.popleft()
            if len(calls) >= self.limit:
                return False
            calls.append(now)
            return True


_reports = _RateLimit(REPORTS_PER_MINUTE)


@router.post(
    "/client-errors",
    response_model=ClientErrorOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Report an error a browser met; ten a minute per account",
    responses=refusals(QuotaExceeded),
)
async def report_client_error(body: ClientErrorIn, request: Request, user: CurrentUser) -> ClientErrorOut:
    if not _reports.allow(user.id):
        raise QuotaExceeded(
            "Too many error reports; the next minute's will be taken", limit=REPORTS_PER_MINUTE
        )
    incident_id = None
    if body.request_id and body.kind == "http":
        # The server already filed this request: the browser adds what led to it.
        incident_id = await run_in_threadpool(
            browser.attach_breadcrumbs, body.request_id, user.id, body.breadcrumbs
        )
    if incident_id is None:
        incident_id = await run_in_threadpool(browser.record_browser, body, request, user.id)
    return ClientErrorOut(incident=incident_id)
