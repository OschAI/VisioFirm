"""Filters in the address of a request that changes things: an unknown one is refused, never ignored.

FastAPI leaves out what a route does not declare, and takes the last of a parameter sent twice. For a request that
deletes or replaces, that is everything instead of what was meant.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import get_args, get_origin

from fastapi import Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from visiofirm.api import page_person
from visiofirm.errors import IncompleteScope


def _declared(dependant: Dependant) -> Iterator[tuple[str, bool]]:
    """The query parameters of a route and of what it depends on, and whether each may be repeated."""
    for field in dependant.query_params:
        yield field.alias, _takes_many(field.field_info.annotation)
    for inner in dependant.dependencies:
        yield from _declared(inner)


def _takes_many(annotation: object) -> bool:
    return get_origin(annotation) is list or any(map(_takes_many, get_args(annotation)))


def check_filters(request: Request) -> None:
    """Refuse a query parameter that a route that changes something does not know, or would take only the last of."""
    route = request.scope["route"]
    if request.method in ("GET", "HEAD") or not isinstance(route, APIRoute):
        return
    declared = dict(_declared(route.dependant))
    for name in request.query_params.keys() - {page_person.PARAMETER}:  # no filter: whom the page is for
        if name not in declared:
            raise IncompleteScope(
                f"There is no parameter '{name}' here", unknown=name, known=sorted(declared)
            )
        if not declared[name] and len(request.query_params.getlist(name)) > 1:
            raise IncompleteScope(f"'{name}' can be given once", repeated=name)


def refuse_body(request: Request) -> None:
    """For a deletion that takes none: with one, it was meant for something under this address.

    ``/projects/./images`` with the images to delete arrives as ``/projects/images``, a project's address.
    """
    if request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers:
        raise IncompleteScope("Deleting this takes no body: was something in it meant instead?")


async def check_deletion(request: Request) -> None:
    """The same for every route that deletes, a plugin's too: ``create_app`` asks it before all else."""
    if request.method == "DELETE":
        check_filters(request)
