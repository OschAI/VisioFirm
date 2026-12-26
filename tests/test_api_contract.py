"""What clients are promised: the OpenAPI document, and which route answers where two could.

``docs/api/openapi.json`` is the document as it was; a change that is meant is written down with
``python docs/generate_api_reference.py``. FastAPI takes the first route that matches, so ``/projects/{name}``
declared first would swallow ``/projects/suggest-name``: ``tests/golden/route_order.txt`` has every such pair.
"""

from __future__ import annotations

import copy
import json
from functools import cache
from itertools import combinations
from pathlib import Path

import pytest
from fastapi import FastAPI

import visiofirm
from tests.app_routes import AppRoute, routes_of
from visiofirm.plugins import registry

ROOT = Path(__file__).resolve().parents[1]
DOCUMENT = ROOT / "docs" / "api" / "openapi.json"
ORDER = ROOT / "tests" / "golden" / "route_order.txt"


@pytest.fixture(scope="module")
def app() -> FastAPI:
    built = visiofirm.create_app()
    if registry.routers:
        pytest.skip("a plugin adds routes of its own")
    return built


def test_the_openapi_document_is_the_recorded_one(app: FastAPI) -> None:
    now = copy.deepcopy(app.openapi())  # it is kept, and served to others
    before = json.loads(DOCUMENT.read_text(encoding="utf-8"))
    del now["info"]["version"], before["info"]["version"]
    parts = [
        f"{part} {name}"
        for part, there in (("path", "paths"), ("model", "components"))
        for name in _differing(_part(before, there), _part(now, there))
    ]
    assert not parts, f"changed: {parts}; if that is meant, run python docs/generate_api_reference.py"
    assert now == before


def _part(document: dict[str, dict[str, object]], name: str) -> dict[str, object]:
    found = document[name]
    if name == "components":
        models = found["schemas"]
        assert isinstance(models, dict)
        return models
    return found


def _differing(before: dict[str, object], now: dict[str, object]) -> list[str]:
    return sorted(name for name in before.keys() | now.keys() if before.get(name) != now.get(name))


def _segments(path: str) -> tuple[str, ...]:
    """Each part of a path: itself, ``*`` for any one, or ``**`` for any number of them."""
    parts = path.strip("/").split("/")
    return tuple("**" if part.endswith(":path}") else "*" if part.startswith("{") else part for part in parts)


@cache
def _meet(one: tuple[str, ...], other: tuple[str, ...]) -> bool:
    """Whether some address matches both."""
    if not one or not other:
        return all(part == "**" for part in one + other)
    if one[0] == "**":
        return _meet(one[1:], other) or _meet(one, other[1:])
    if other[0] == "**":
        return _meet(other, one)
    return (one[0] == other[0] or "*" in (one[0], other[0])) and _meet(one[1:], other[1:])


def _order(routes: list[AppRoute]) -> list[str]:
    return sorted(
        f"{first.method} {first.path} before {second.path}"
        for first, second in combinations(routes, 2)
        if first.method == second.method and _meet(_segments(first.path), _segments(second.path))
    )


def test_where_two_routes_match_the_same_one_answers_as_before(app: FastAPI) -> None:
    now = _order(routes_of(app))
    assert now == ORDER.read_text(encoding="utf-8").splitlines()


def test_no_route_is_hidden_by_one_before_it() -> None:
    hidden = [line for line in ORDER.read_text(encoding="utf-8").splitlines() if _swallows(line)]
    assert hidden == []


def _swallows(line: str) -> bool:
    """Whether the first of a pair takes every address of the second."""
    first, second = (_segments(path) for path in line.partition(" ")[2].split(" before "))
    return "**" not in first + second and all(a in (b, "*") for a, b in zip(first, second, strict=True))


def test_the_order_is_told_apart() -> None:
    literal, any_name = (AppRoute("GET", path, "", False) for path in ("/projects/new", "/projects/{name}"))
    assert _order([literal, any_name]) == ["GET /projects/new before /projects/{name}"]
    assert _swallows(_order([any_name, literal])[0]) and not _swallows(_order([literal, any_name])[0])
    files = AppRoute("GET", "/projects/{file:path}", "", False)
    deeper = AppRoute("GET", "/projects/{name}/runs", "", False)
    assert _order([deeper, files]) and not _order([deeper, literal])
