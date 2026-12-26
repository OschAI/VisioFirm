"""Storing an incident each time it happens. Recording never raises: a failure is logged and the caller goes on."""

from __future__ import annotations

import logging
import platform
import time
import traceback
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from pydantic import JsonValue
from sqlalchemy.exc import IntegrityError

from visiofirm.config import get_settings
from visiofirm.db import incidents
from visiofirm.db.incidents import Group, Happened
from visiofirm.errors import AlreadyStored
from visiofirm.observability import exporters
from visiofirm.observability.context import current_request_id
from visiofirm.observability.incidents.fingerprints import fingerprint, first_line, own_frames, type_name
from visiofirm.observability.incidents.places import Where
from visiofirm.observability.incidents.policy import policy
from visiofirm.observability.redact import redact
from visiofirm.schemas.incidents import IncidentSource
from visiofirm.version import __version__

logger = logging.getLogger(__name__)

_PURGE_EVERY = 3600.0
_last_purge = 0.0


def record_exception(source: IncidentSource, exc: BaseException, *, culprit: str, where: Where) -> str:
    """Store one occurrence of ``exc`` and return its incident's id."""
    title = type_name(exc)
    try:
        message = redact(first_line(str(exc))) or title
        trace = redact("".join(traceback.format_exception(exc)))
        frames = own_frames(exc)
    except Exception:  # an exception whose str() fails is still an incident
        logger.exception("Could not describe %s", title)
        message, trace, frames = title, "", []
    group_id = fingerprint(source, title, culprit, frames, message)
    return store(Group(group_id, source, title, message, culprit), trace, where)


def store(group: Group, trace: str, where: Where) -> str:
    """Count one occurrence, and return the incident's id."""
    try:
        _add(group, _happened(trace, where), keep=policy().max_events)
    except Exception:  # recording an error must never raise another
        logger.exception("Could not record incident %s", group.id)
    _purge_now_and_then()
    return group.id


def _add(group: Group, happened: Happened, *, keep: int) -> None:
    """Again when two first occurrences came at once, and without a person or a project that is gone by now."""
    nowhere, of_nobody = replace(happened, project_id=None), replace(happened, user_id=None)
    refused: Exception | None = None
    for each in (happened, happened, nowhere, of_nobody, replace(nowhere, user_id=None)):
        try:
            incidents.add(group, each, keep=keep)
            return
        except (AlreadyStored, IntegrityError) as exc:
            refused = exc
    if refused is not None:
        raise refused


def _happened(trace: str, where: Where) -> Happened:
    return Happened(
        release=__version__,
        traceback=trace,
        request_id=where.request_id or current_request_id(),
        user_id=where.user_id,
        project_id=where.project_id,
        route=where.route,
        method=where.method,
        status=where.status,
        duration_ms=where.duration_ms,
        user_agent=where.user_agent,
        trace_id=exporters.current_trace_id(),
        context={**_server(), **where.context},
        breadcrumbs=where.breadcrumbs,
    )


def _server() -> dict[str, JsonValue]:
    """The machine's shape, not its name: a host name can be a person's."""
    database = get_settings().database_kind
    return {"server": f"Python {platform.python_version()} · {database} · {platform.system()}"}


def purge() -> int:
    """Drop incidents not seen within the retention window, and older events; returns incidents dropped."""
    return incidents.purge(datetime.now(UTC) - timedelta(days=policy().retention_days))


def _purge_now_and_then() -> None:
    global _last_purge
    if time.monotonic() - _last_purge < _PURGE_EVERY:
        return
    _last_purge = time.monotonic()
    try:
        purge()
    except Exception:  # housekeeping, retried within the hour
        logger.exception("Could not purge old incidents")
