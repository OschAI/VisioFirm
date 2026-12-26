"""Tools for the caller's own preferences."""

from __future__ import annotations

from visiofirm.agent.tools.answers import as_json
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import parameters
from visiofirm.schemas.account import Preferences


def get_preferences(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm import preferences

    return ToolResult(data=preferences.load(ctx.user.id).model_dump())


def set_preferences(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm import preferences

    changes: dict[str, object] = args.without("reset")
    if args.get("reset"):  # one write, so a refused change leaves them as they were
        changes = {**Preferences().model_dump(exclude=set(preferences.KEPT_ON_RESET)), **changes}
    return ToolResult(data=preferences.update_preferences(ctx.user.id, as_json(changes)).model_dump())


TOOLS: list[Tool] = [
    Tool(
        "get_preferences",
        "Your preferences in the editor: opacity, line thickness, labels, handles, zoom, autosave, and your own "
        "shortcuts by action id.",
        parameters(),
        get_preferences,
    ),
    Tool(
        "set_preferences",
        "Change some of your preferences; the others stay. Opacity and thickness scale each "
        "project's annotation layout (1 = as the project sets it). shortcuts replaces all of your own keys, so "
        "send back the ones get_preferences shows with your change. reset puts every one except shortcuts and the "
        "tours seen back to its default first.",
        parameters(**Preferences.model_json_schema()["properties"], reset={"type": "boolean"}),
        set_preferences,
        scope="write",
        unasked=False,
    ),
]
