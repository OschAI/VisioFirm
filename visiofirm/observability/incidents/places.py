"""Where an error happened: the request, who, which project, how long it took."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Collection
from dataclasses import dataclass, field
from functools import lru_cache

from fastapi.routing import iter_route_contexts
from pydantic import JsonValue
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.routing import BaseRoute, compile_path

from visiofirm.core.actor import Actor
from visiofirm.db import projects
from visiofirm.observability.context import current_request_id
from visiofirm.schemas.incidents import Crumb

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Where:
    """What placed one occurrence: the request, who, which project, how long it took."""

    request_id: str | None = None  # the current request's when not given
    user_id: int | None = None
    project_id: int | None = None
    route: str | None = None
    method: str | None = None
    status: int | None = None
    duration_ms: int | None = None
    user_agent: str | None = None
    context: dict[str, JsonValue] = field(default_factory=dict)
    breadcrumbs: list[Crumb] = field(default_factory=list)


@lru_cache(maxsize=4)
def _templates(app: Starlette) -> tuple[tuple[BaseRoute, re.Pattern[str], Collection[str], str], ...]:
    """Every route with its full template, the prefixes of the routers it is in included."""
    found = []
    for at in iter_route_contexts(app.router.routes):
        template = at.path_format or at.path
        if template:
            found.append(
                (at.original_route, compile_path(template)[0], frozenset(at.methods or ()), template)
            )
    return tuple(found)


def route_template(request: Request, path: str | None = None, method: str = "GET") -> str:
    """The route a path matches, e.g. ``/api/v1/projects/{name}/images/{filename}``; ``(unmatched)`` if none.

    Without ``path``, the route that served ``request``.
    """
    templates = _templates(request.app)
    served = request.scope.get("route") if path is None else None
    if served is not None:
        for route, _, _, template in templates:
            if route is served:
                return template
    path = path or request.scope.get("path", "")
    for _, regex, methods, template in templates:
        if regex.match(path) and (not methods or method in methods):
            return template
    return "(unmatched)"


def where_from_request(request: Request, status: int) -> Where:
    """Who, which project and how long, for an error answered to ``request``."""
    state = request.scope.get("state", {})
    started = state.get("started")
    actor = state.get("actor")
    who = actor if isinstance(actor, Actor) else None
    folder = request.scope.get("path_params", {}).get("name")
    try:
        project_id = projects.id_of(folder) if isinstance(folder, str) else None
    except Exception:  # the database may be what failed
        logger.exception("Could not read which project %s is", folder)
        project_id = None
    return Where(
        request_id=state.get("request_id") or current_request_id(),
        user_id=who.user_id if who else None,
        project_id=project_id,
        route=route_template(request),
        method=request.method,
        status=status,
        duration_ms=round((time.perf_counter() - started) * 1000) if started else None,
        user_agent=request.headers.get("user-agent"),
        context={"channel": who.channel} if who else {},
    )
