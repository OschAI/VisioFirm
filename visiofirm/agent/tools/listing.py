"""Every tool there is, those a caller is offered, and what the policy says of one."""

from __future__ import annotations

import logging
from collections.abc import Mapping

from visiofirm.accounts.administrators import may_administer
from visiofirm.agent.tools import (
    admin,
    analytics,
    bulk,
    classes,
    columns,
    comments,
    depth,
    detect,
    exports,
    flags,
    images,
    incidents,
    jobs,
    me,
    meta,
    ocr,
    orgs,
    predictions,
    projects,
    responses,
    runs,
    scenes,
    schema,
    segment,
    sets,
    similarity,
    tasks,
    templates,
    tracks,
    uploads,
    versions,
    videos,
    webhooks,
    workflow,
)
from visiofirm.agent.tools import annotations as annotating  # __future__ has the name
from visiofirm.agent.tools.base import Tool, ToolContext
from visiofirm.errors import NotFound
from visiofirm.plugins import feature_enabled, registry

logger = logging.getLogger(__name__)


# In the order a model reads them in.
FEATURES = (
    projects,
    images,
    similarity,
    annotating,
    predictions,
    detect,
    segment,
    flags,
    comments,
    sets,
    classes,
    tasks,
    schema,
    columns,
    responses,
    templates,
    versions,
    videos,
    tracks,
    depth,
    scenes,
    ocr,
    runs,
    workflow,
    bulk,
    analytics,
    exports,
    uploads,
    jobs,
    me,
    orgs,
    webhooks,
    meta,
    admin,
    incidents,
)


def every_tool(ctx: ToolContext | None) -> list[Tool]:
    """The tools of VisioFirm and of its plugins, those of a feature that is off left out."""
    tools = [tool for feature in FEATURES for tool in feature.TOOLS]
    for provider in registry.tool_providers:
        try:
            tools.extend(provider(ctx))
        except Exception:  # a broken provider must not hide the core tools
            logger.exception("Tool provider failed")
    return [t for t in tools if t.feature is None or feature_enabled(t.feature)]


def catalogue(ctx: ToolContext | None = None) -> list[Tool]:
    """Every tool available to this caller: the core set, plus plugin tools.

    Administrator tools are listed only to a caller who may use them.
    """
    administers = ctx is not None and may_administer(ctx.user.id)
    return [t for t in every_tool(ctx) if administers or not t.admin]


def find(name: str, ctx: ToolContext | None = None) -> Tool:
    """A tool by name, listed or not: an unlisted admin tool is refused with its reason when called."""
    for tool in every_tool(ctx):
        if name == tool.name or name in tool.aliases:
            return tool
    raise NotFound("No such tool", tool=name)


def ruled(ctx: ToolContext, tool: Tool) -> str | None:
    """What the first plugin with a rule for the tool says; None where nobody has one."""
    return next((said for rule in registry.tool_policies if (said := rule(ctx, tool.name))), None)


def policy_for(ctx: ToolContext, tool: Tool, args: Mapping[str, object] | None = None) -> str:
    """allow | approve | deny, from plugins; by default what :meth:`Tool.needs_a_person` says.

    A rule's "allow" skips the question: that is its workspace's choice.
    """
    return ruled(ctx, tool) or ("approve" if tool.needs_a_person(args or {}) else "allow")
