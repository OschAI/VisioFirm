"""The tools an agent can use on VisioFirm.

One catalogue, three consumers: the in-app chat calls these in-process, the
REST endpoints under ``/api/v1/agent/tools`` serve them to anything that can
make an HTTP request, and the separate ``visiofirm-mcp`` server turns those
endpoints into MCP tools. A tool added here appears in all three.

Each module holds one feature's tools, under the name the feature has in ``api/v1``. A plugin adds
its own through ``registry.tool_providers``; what it needs for that is imported from here.

Design rules, each from how agents actually fail:

* The model never draws geometry from scratch. It asks a detector
  (``detect``) or the click segmenter (``segment``) and reviews the
  result on a rendered image whose boxes carry their ids (``view_image``).
* Agent work lands as **suggestions** for a person to accept; flagging is
  always available as an alternative to guessing.
* Destructive tools refuse to act without ``confirm: true`` and return a
  dry-run of what they would do instead. The chat asks the user, whose yes a
  ``confirm: true`` of the model does not replace.
"""

from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.calling import call, preview
from visiofirm.agent.tools.listing import catalogue, every_tool, find, policy_for, ruled

__all__ = [
    "JSON",
    "Tool",
    "ToolContext",
    "ToolResult",
    "call",
    "catalogue",
    "every_tool",
    "find",
    "policy_for",
    "preview",
    "ruled",
]
