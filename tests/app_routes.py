"""The routes of the app, its pages and the plugins' included, in the order in which it tries them."""

from __future__ import annotations

from dataclasses import dataclass
from inspect import iscoroutinefunction

from fastapi import FastAPI
from fastapi.routing import iter_route_contexts


@dataclass(frozen=True, slots=True)
class AppRoute:
    method: str
    path: str
    endpoint: str  # its module and its name
    awaits: bool  # ``async def``: it runs on the event loop

    @property
    def named(self) -> str:
        return f"{self.method} {self.path}"


def routes_of(app: FastAPI) -> list[AppRoute]:
    """Every route by method and path. Mounted folders, such as ``/static``, are none."""
    found = []
    for route in iter_route_contexts(app.router.routes):
        if route.endpoint is None or route.path is None:
            continue
        where = f"{route.endpoint.__module__}.{route.endpoint.__qualname__}"
        for method in sorted((route.methods or set()) - {"HEAD"}):
            found.append(AppRoute(method, route.path, where, iscoroutinefunction(route.endpoint)))
    return found
