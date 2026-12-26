"""Half of a surrogate pair, which no database keeps, is refused wherever a request's body has a text."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest

from tests.test_route_rights import NEEDS, STORES, Site, site

pytestmark = pytest.mark.slow
__all__ = ["site"]
BROKEN = "a\ud800b"


def _texts(value: object, path: tuple[str | int, ...] = ()) -> Iterator[tuple[str | int, ...]]:
    if isinstance(value, str):
        yield path
    for key, inner in (
        value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    ):
        yield from _texts(inner, (*path, key))


def _with(value: object, path: tuple[str | int, ...]) -> object:
    if not path:
        return BROKEN
    found = json.loads(json.dumps(value))
    found[path[0]] = _with(found[path[0]], path[1:])
    return found


ASKED = [
    pytest.param(route, _with(dict(sent.json), path), id=f"{route} {'.'.join(map(str, path))}")
    for route, sent in (NEEDS | STORES).items()
    for path in _texts(dict(sent.json))
]


@pytest.mark.parametrize(("route", "body"), ASKED)
def test_a_broken_character_is_the_callers_mistake(site: Site, route: str, body: object) -> None:
    method, _, path = route.partition(" ")
    subjects = site.subjects(path)
    for name, value in subjects.items():
        path = path.replace(name, str(value))
    site.client.cookies.clear()
    headers = {**site.headers("owner"), "Content-Type": "application/json"}
    said = json.dumps(body).replace("{name}", str(subjects["{name}"]))
    answer = site.client.request(method, path, content=said, headers=headers)
    assert 400 <= answer.status_code < 500, answer.text
