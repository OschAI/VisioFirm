"""What the routes tell the plugins that somebody is about to do; the tools: test_tool_rights.py."""

from __future__ import annotations

import pytest

from tests import test_route_rights as routes
from tests.route_rights import NAMED
from tests.test_route_rights import NEEDS, ROUTES, Sent, Site
from visiofirm.plugins import registry

site = routes.site  # the fixture


@pytest.mark.parametrize(
    "route", [route for route in ROUTES if "/api/v1/projects/{name}" in route or "/webhooks" in route]
)
def test_a_plugin_is_told_what_leaves_and_what_goes(
    site: Site, route: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else its roles take a deletion for any other change, and an export for a look."""
    asked: set[str | None] = set()

    def note(folder: str, user_id: int, write: bool, action: str | None) -> None:
        asked.add(action)

    monkeypatch.setattr(registry, "project_authorizers", [note])
    site.ask("owner", route, site.subjects(route.partition(" ")[2]))
    if route.startswith("GET /api/v1/webhooks"):
        asked.discard("settings")  # whether they may read the whole address, which may hold a secret
    named = NAMED.get(ROUTES[route])
    assert asked & set(NAMED.values()) == ({named} if named else set())


TO_A_BRANCH = "PUT /api/v1/projects/{name}/images/{filename}/annotations"


@pytest.mark.parametrize(
    "route", [r for r in ROUTES if "/api/v1/projects/{name}" in r and not r.startswith("GET")]
)
def test_only_what_writes_to_a_branch_says_so(
    site: Site, route: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``?ref=anything`` made any write one to a branch, which a plugin that protects main lets through."""
    asked: set[str | None] = set()
    note = [lambda folder, user_id, write, action: asked.add(action)]
    monkeypatch.setattr(registry, "project_authorizers", note)
    sent = NEEDS.get(route, Sent())
    monkeypatch.setitem(NEEDS, route, Sent(sent.json, sent.data, sent.file, "?ref=side"))
    site.ask("owner", route, site.subjects(route.partition(" ")[2]))
    assert ("branch" in asked) == (route == TO_A_BRANCH)


@pytest.mark.parametrize(
    ("route", "body"),
    [
        ("POST /api/v1/projects/{name}/annotations/batch", {"annotations": {"a.png": []}, "ref": "side"}),
        ("POST /api/v1/projects/{name}/versions/commits", {"message": "x", "branch": "side"}),
    ],
)
def test_a_branch_in_the_body_is_named_too(
    site: Site, route: str, body: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: set[str | None] = set()
    note = [lambda folder, user_id, write, action: asked.add(action)]
    monkeypatch.setattr(registry, "project_authorizers", note)
    monkeypatch.setitem(NEEDS, route, Sent(body))
    site.ask("owner", route, site.subjects(route.partition(" ")[2]))
    assert asked == {"branch"}
