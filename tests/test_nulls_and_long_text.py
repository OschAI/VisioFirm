"""Null, and text longer than a column keeps, in every field of every body: refused or taken, but no unexpected error."""

from __future__ import annotations

import pytest

from tests.test_route_rights import FAILS, NEEDS, ROUTES, STORES, Sent, Site, site

__all__ = ["site"]


@pytest.fixture(autouse=True)
def no_work(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    """A job is taken, and does nothing: a model would still be at it in the tests that follow."""
    jobs = site.app.state.jobs
    submit = jobs.submit
    monkeypatch.setattr(
        jobs, "submit", lambda kind, key, _work, **how: submit(kind, key, lambda _handle: {}, **how)
    )


def _fields(site: Site, route: str) -> list[str]:
    """What the JSON body of a route has, by its contract."""
    method, _, path = route.partition(" ")
    document = site.app.openapi()
    asked = document["paths"].get(path, {}).get(method.lower(), {})
    content = asked.get("requestBody", {}).get("content", {}).get("application/json", {})
    named = content.get("schema", {}).get("$ref", "").rpartition("/")[2]
    return list(document["components"]["schemas"].get(named, {}).get("properties", {}))


@pytest.mark.parametrize("odd", [None, "e" * 5000], ids=["null", "long"])
@pytest.mark.parametrize("route", [r for r in ROUTES if not r.startswith("GET ") and r not in FAILS])
def test_it_is_no_unexpected_error(
    site: Site, route: str, odd: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = STORES.get(route, Sent())
    caller = "admin" if ROUTES[route] == "administers the server" else "owner"
    told = {}
    for name in _fields(site, route):
        for value in (odd, [odd]):
            monkeypatch.setitem(NEEDS, route, Sent({**sent.json, name: value}, query=sent.query))
            answer = site.ask(caller, route, site.subjects(route.partition(" ")[2]))
            told[f"{name}={str(value)[:10]}"] = f"{answer.status_code} {answer.text[:300]}"
    assert not [answer for answer in told.values() if answer.startswith("5")], told
