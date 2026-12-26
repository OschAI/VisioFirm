"""Incident tools for agents: the admin console's Incidents section.

Administrator tools, listed and run like those of :mod:`~visiofirm.agent.tools.admin`:
only for an install administrator, and for an agent only while "Agents may
use admin tokens" is on. What they return is already redacted.
"""

from __future__ import annotations

from datetime import datetime
from typing import get_args

from pydantic import TypeAdapter

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import parameters
from visiofirm.domain import IncidentSource, IncidentStatus
from visiofirm.observability.incidents import reading
from visiofirm.schemas.incidents import IncidentStatusIn

_STATUS = TypeAdapter[IncidentStatus](IncidentStatus)
_SOURCE = TypeAdapter[IncidentSource](IncidentSource)
_TIME = TypeAdapter[datetime](datetime)

ID = {"type": "string", "description": "The incident's id, as list_incidents gives it."}


def list_incidents(ctx: ToolContext, args: Arguments) -> ToolResult:
    found = reading.list_incidents(
        status=args.maybe("status", _STATUS),
        source=args.maybe("source", _SOURCE),
        since=args.maybe("since", _TIME),
        search=args.maybe_text("search"),
        release=args.maybe_text("release"),
        project_name=args.maybe_text("project_name"),
        limit=(args.maybe_integer("limit") or 50),
    )
    return ToolResult(data={"incidents": [i.model_dump(mode="json") for i in found]})


def get_incident(ctx: ToolContext, args: Arguments) -> ToolResult:
    found = reading.get_incident(args.text("incident")).model_dump(mode="json")
    if args.get("events"):
        events = reading.incident_events(args.text("incident"), args.integer("events"))
        found["events"] = [event.model_dump(mode="json") for event in events]
    return ToolResult(data=found)


def set_incident_status(ctx: ToolContext, args: Arguments) -> ToolResult:
    status = IncidentStatusIn.model_validate({"status": args.text("status")}).status
    return ToolResult(data=reading.set_status(args.text("incident"), status).model_dump(mode="json"))


TOOLS: list[Tool] = [
    Tool(
        "list_incidents",
        "Install administrators: unexpected errors from the server, background jobs, agents and browsers, "
        "grouped by where they happen, most recently seen first, with counts and a 14-day trend.",
        parameters(
            status={"type": "string", "enum": list(get_args(IncidentStatus))},
            source={"type": "string", "enum": list(get_args(IncidentSource))},
            search={
                "type": "string",
                "description": "Match the type, message, place, incident or request id.",
            },
            since={"type": "string", "description": "Only those seen since this ISO 8601 time."},
            release={"type": "string", "description": "Only those last seen on this release."},
            project_name={"type": "string", "description": "Only those with an event in this project."},
            limit={"type": "integer", "minimum": 1, "maximum": 1000},
        ),
        list_incidents,
        admin=True,
    ),
    Tool(
        "get_incident",
        "Install administrators: one incident with its latest event -- request id, route, timing, "
        "redacted traceback and the breadcrumbs that led to it.",
        parameters(
            ["incident"],
            incident=ID,
            events={
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "description": "Also this many of its events, newest first.",
            },
        ),
        get_incident,
        admin=True,
    ),
    Tool(
        "set_incident_status",
        "Install administrators: resolve, ignore or reopen an incident. A resolved one reopens by itself "
        "if it happens again on a newer release.",
        parameters(
            ["incident", "status"],
            incident=ID,
            status={"type": "string", "enum": list(get_args(IncidentStatus))},
        ),
        set_incident_status,
        scope="write",
        admin=True,
        unasked=False,
    ),
]
