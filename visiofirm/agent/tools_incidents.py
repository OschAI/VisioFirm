"""Incident tools for agents: the admin console's Incidents section.

Administrator tools, listed and run like those in :mod:`visiofirm.agent.admin_tools`:
only for an install administrator, and for an agent only while "Agents may
use admin tokens" is on. What they return is already redacted.
"""

from __future__ import annotations

from datetime import datetime
from typing import get_args

from pydantic import TypeAdapter

from visiofirm.agent.tools import JSON, Tool, ToolContext, ToolResult, _obj
from visiofirm.domain import IncidentSource, IncidentStatus
from visiofirm.observability import incidents
from visiofirm.schemas_incidents import IncidentStatusIn

ID = {"type": "string", "description": "The incident's id, as list_incidents gives it."}


def list_incidents(ctx: ToolContext, args: JSON) -> ToolResult:
    found = incidents.list_incidents(
        status=args.get("status"),
        source=args.get("source"),
        since=TypeAdapter(datetime | None).validate_python(args.get("since")),
        search=args.get("search"),
        release=args.get("release"),
        project_name=args.get("project_name"),
        limit=int(args.get("limit") or 50),
    )
    return ToolResult(data={"incidents": [i.model_dump(mode="json") for i in found]})


def get_incident(ctx: ToolContext, args: JSON) -> ToolResult:
    found = incidents.get_incident(str(args["incident"])).model_dump(mode="json")
    if args.get("events"):
        events = incidents.incident_events(str(args["incident"]), int(args["events"]))
        found["events"] = [event.model_dump(mode="json") for event in events]
    return ToolResult(data=found)


def set_incident_status(ctx: ToolContext, args: JSON) -> ToolResult:
    status = IncidentStatusIn.model_validate({"status": args["status"]}).status
    return ToolResult(data=incidents.set_status(str(args["incident"]), status).model_dump(mode="json"))


INCIDENT_TOOLS: list[Tool] = [
    Tool(
        "list_incidents",
        "Install administrators: unexpected errors from the server, background jobs, agents and browsers, "
        "grouped by where they happen, most recently seen first, with counts and a 14-day trend.",
        _obj(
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
        _obj(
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
        _obj(
            ["incident", "status"],
            incident=ID,
            status={"type": "string", "enum": list(get_args(IncidentStatus))},
        ),
        set_incident_status,
        scope="write",
        admin=True,
    ),
]
