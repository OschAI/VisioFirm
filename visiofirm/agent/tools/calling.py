"""Running one tool: its scope, its policy, its arguments, and errors a model can read."""

from __future__ import annotations

import json
import logging

from pydantic import ValidationError

from visiofirm import events
from visiofirm.accounts.administrators import require_admin
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Handler, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import check_flags
from visiofirm.agent.tools.listing import find, policy_for
from visiofirm.core import actor
from visiofirm.core.scratch import full_disk
from visiofirm.errors import VisioFirmError, problems_in
from visiofirm.observability.incidents import places, recording

logger = logging.getLogger(__name__)


def _file_incident(ctx: ToolContext, name: str, exc: Exception) -> str:
    where = places.Where(user_id=ctx.user.id, context={"tool": name, "agent_session": ctx.session_id})
    return recording.record_exception("agent", exc, culprit=f"tool {name}", where=where)


def _refused(exc: VisioFirmError) -> ToolResult:
    context = json.dumps(exc.context, default=str) if exc.context else ""
    return ToolResult(text=f"{exc.detail} {context}".strip(), is_error=True)


def _broken(ctx: ToolContext, name: str, exc: Exception) -> ToolResult:
    """A bug, filed as an incident: the agent gets its id."""
    logger.exception("tool %s failed", name)
    incident = _file_incident(ctx, name, exc)
    return ToolResult(
        text=f"{name} failed on an unexpected error (incident {incident}). "
        "The administrator can see it under Incidents.",
        is_error=True,
    )


def call(ctx: ToolContext, name: str, args: JSON, *, approved: bool = False) -> ToolResult:
    """Run one tool as the context's user, turning domain errors into tool errors.

    ``approved`` is the chat's "the user said yes" to what :func:`preview` said: it stands in for
    ``confirm: true`` on the tools that take one.
    """
    tool = find(name, ctx)
    given = Arguments(args or {})
    if approved and "confirm" in tool.properties():
        given["confirm"] = True
    return _run(ctx, name, tool, tool.handler, given)


def preview(ctx: ToolContext, name: str, args: JSON) -> ToolResult | None:
    """What a call would do, which changes nothing; None for a tool that cannot say."""
    tool = find(name, ctx)
    given = Arguments({**args, "confirm": False})
    if tool.preview is not None:
        return _run(ctx, name, tool, tool.preview, given)
    return _run(ctx, name, tool, tool.handler, given) if tool.destructive else None


def _run(ctx: ToolContext, name: str, tool: Tool, handler: Handler, given: Arguments) -> ToolResult:
    who = actor.current()
    if tool.scope == "write" and not who.allows("write"):
        return ToolResult(text="This token is read-only.", is_error=True)
    if policy_for(ctx, tool) == "deny":
        return ToolResult(text=f"Policy does not allow agents to use {name}.", is_error=True)
    try:
        check_flags(tool, given)
        if tool.admin:
            require_admin(ctx.user.id)
        result = handler(ctx, given)
    except VisioFirmError as exc:
        result = _refused(exc)
    except KeyError as exc:
        result = ToolResult(text=f"Bad arguments for {name}: {exc.args[0]} is missing", is_error=True)
    except ValidationError as exc:
        result = ToolResult(text=f"Bad arguments for {name}: {'; '.join(problems_in(exc))}", is_error=True)
    except (TypeError, ValueError) as exc:
        result = ToolResult(text=f"Bad arguments for {name}: {exc}", is_error=True)
    except Exception as exc:  # a full disk or a bug
        full = full_disk(exc)
        result = _refused(full) if full else _broken(ctx, name, exc)
    events.emit(
        "agent.tool_called",
        target=name,
        arguments={k: v for k, v in given.items() if k not in ("annotations", "predictions")},
        is_error=result.is_error,
        session=ctx.session_id,
    )
    return result
