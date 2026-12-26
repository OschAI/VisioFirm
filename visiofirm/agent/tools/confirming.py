"""Destructive tools refuse to act without ``confirm: true`` and say what they would do instead."""

from __future__ import annotations

import json
from collections.abc import Callable

from visiofirm.agent.tools.base import JSON, Tool, ToolResult
from visiofirm.db.engine import rehearse
from visiofirm.errors import ValidationFailed


def check_flags(tool: Tool, args: JSON) -> None:
    """Refuse anything but true or false for the arguments the tool declares as booleans.

    A model may send the text "false", which Python counts as true: read as a
    yes, it would delete what the caller asked to keep. An unknown argument of
    a destructive tool is refused as well: it may be a filter, misspelt.
    """
    properties = tool.properties()
    unknown = sorted(args.keys() - properties.keys() - {"project"}) if tool.destructive else []
    if unknown:
        raise ValidationFailed(f"{tool.name} has no such argument", unknown=unknown, known=sorted(properties))
    for key, declared in properties.items():
        if declared.get("type") == "boolean" and key in args and not isinstance(args[key], bool):
            raise ValidationFailed(f"{key} must be true or false", given=args[key])


def confirmed(args: JSON) -> bool:
    return args.get("confirm") is True


def confirm(
    args: JSON, preview: Callable[[], object], act: Callable[[], object], what: str, *, rehearsed: bool = True
) -> ToolResult:
    """Do it once confirmed, and before that say what it would do.

    The dry run rehearses ``act``, so what the real call would refuse is
    refused at once. ``rehearsed`` is False where the act reaches beyond the
    database, or where the preview is the service's own dry run of it; the
    preview then makes the same checks itself.
    """
    if not confirmed(args):
        found = preview()
        if rehearsed:
            rehearse(act)
        return ToolResult(
            text=f"Dry run ({what}): {json.dumps(found, default=str)}. Nothing changed. "
            "Call again with confirm=true to do it.",
            data={"dry_run": True, **(found if isinstance(found, dict) else {"result": found})},
        )
    result = act()
    return ToolResult(data=result if isinstance(result, dict) else {"result": result})
