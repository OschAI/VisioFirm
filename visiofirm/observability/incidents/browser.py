"""What browsers report."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from starlette.requests import Request

from visiofirm.db import incidents
from visiofirm.db.incidents import Group
from visiofirm.observability.browser_stack import restore, script_frames
from visiofirm.observability.context import current_request_id
from visiofirm.observability.incidents.fingerprints import fingerprint, first_line
from visiofirm.observability.incidents.places import Where, route_template
from visiofirm.observability.incidents.recording import logger, store
from visiofirm.observability.redact import redact
from visiofirm.schemas.incidents import ClientErrorIn, Crumb


def attach_breadcrumbs(request_id: str, user_id: int, crumbs: list[Crumb]) -> str | None:
    """Give a server event the browser's breadcrumbs; its incident's id, or None when there is no such event."""
    since = datetime.now(UTC) - timedelta(hours=1)
    return incidents.set_breadcrumbs(request_id, user_id, [_redacted(c) for c in crumbs], since=since)


def _redacted(crumb: Crumb) -> Crumb:
    return crumb.model_copy(update={"message": redact(crumb.message)})


def record_browser(report: ClientErrorIn, request: Request, user_id: int) -> str:
    """Store what a browser reported, under a ``browser`` incident."""
    crumbs = [_redacted(c) for c in report.breadcrumbs]
    trace = restore(report.stack or "")
    page = route_template(request, report.page)
    if report.kind == "http":
        # A 5xx with no incident of the server's own: a proxy or a gateway answered.
        target = route_template(request, report.url or "", report.method or "GET")
        title, culprit = f"HTTP {report.status}", f"{report.method or 'GET'} {target}"
        frames: list[str] = []
    else:
        title, culprit = report.name or "Error", f"page {page}"
        frames = script_frames(trace)
    message = redact(first_line(report.message)) or title
    stack = redact(trace)
    group = Group(fingerprint("browser", title, culprit, frames, message), "browser", title, message, culprit)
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
    return store(group, stack, where)
