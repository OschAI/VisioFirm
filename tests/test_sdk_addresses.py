"""No value takes a request of the SDK to another route: ``columns.remove("..")`` deleted the project.

Every request goes to a stand-in that records it. The address is judged as a server or a proxy reads it: decoded,
then folded."""

from __future__ import annotations

import ast
import asyncio
import inspect
import posixpath
import re
import textwrap
from collections.abc import Callable, Iterator
from contextlib import suppress
from itertools import product
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
from sdk_source import routes_in

import visiofirm.sdk
from visiofirm.errors import ValidationFailed, VisioFirmError
from visiofirm.sdk import AsyncClient, AsyncProject, Client, Project

BAD = [
    "..",
    ".",
    "",
    "a/../..",
    "a/b",
    "/",
    "#x",
    "?x",
    "%2e%2e",
    "Cars/classes/car",
    "..\\..",
    "a\\..",
    "..;",
    "..;x",
]
# The address goes on to its end, slashes and all.
WHOLE_REST = {"tag"}
SOURCES = Path(visiofirm.sdk.__file__).parent
CLIENTS = {"blocking": (Client, Project, "_sync"), "async": (AsyncClient, AsyncProject, "_async")}


class Site(httpx.BaseTransport, httpx.AsyncBaseTransport):
    """One client, blocking or not, and a server that refuses everything, having noted what was asked."""

    def __init__(self, kind: str) -> None:
        client_type, self.project_type, self.folder = CLIENTS[kind]
        self.asked: list[tuple[str, str]] = []
        self.client = client_type("http://vf.test", retries=0)
        http = httpx.Client if kind == "blocking" else httpx.AsyncClient
        self.client._http = http(base_url="http://vf.test", transport=self)
        self.client._on_disk = self.no_disk
        self.runner = asyncio.Runner()  # one: Windows runs out of connections for thousands of loops

    @staticmethod
    def no_disk(action: Callable) -> None:
        """``upload("/")`` would walk the whole disk of whoever runs the tests."""
        raise OSError("not in this test")

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.asked.append((request.method, request.url.raw_path.decode().partition("?")[0]))
        return httpx.Response(404, json={"error": "not_found", "detail": "Not here"})

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return self.handle_request(request)

    def ask(self, use: Callable, *args: object, **options: object) -> list[tuple[str, str]]:
        """What the call sends; what it raises is not looked at."""
        self.asked = []

        async def awaited() -> None:
            found = use(*args, **options)
            if inspect.isasyncgen(found):
                await anext(found)
            elif inspect.isawaitable(found):
                await found
            elif inspect.isgenerator(found):
                next(found)

        with suppress(VisioFirmError, TypeError, ValueError, AttributeError, OSError):
            self.runner.run(awaited())
        return self.asked


@pytest.fixture(params=CLIENTS)
def site(request) -> Iterator[Site]:
    site = Site(request.param)
    with site.runner:
        yield site


def _is_plain(decoded: str) -> bool:
    """No proxy that takes a backslash for a slash, or leaves out what follows a semicolon, finds dots in it."""
    return not {".", ".."} & {part.partition(";")[0] for part in re.split(r"[/\\]", decoded)}


def _is(route: str, address: str) -> bool:
    """Whether a server that decodes ``address``, and a proxy that folds it as well, find ``route`` there."""
    shape = re.sub(r"\{(\w+)\}", lambda m: "(.+)" if m[1] in WHOLE_REST else "([^/]+)", "/api/v1" + route)
    decoded = unquote(address)
    return (
        bool(re.fullmatch(shape, decoded)) and posixpath.normpath(decoded) == decoded and _is_plain(decoded)
    )


def _params(route: str) -> list[str]:
    return re.findall(r"\{(\w+)\}", route)


def _routes(folder: str) -> set[tuple[str, str]]:
    trees = (ast.parse(source.read_text(encoding="utf-8")) for source in (SOURCES / folder).rglob("*.py"))
    return {route for tree in trees for route in routes_in(tree)}


def test_every_route_is_the_one_asked_whatever_its_values(site):
    """Each value of each route of the source in turn, the others being ordinary."""
    routes = {route for route in _routes(site.folder) if _params(route[1])}
    assert len(routes) > 100
    wrong = []
    for method, route in sorted(routes):
        ordinary = dict.fromkeys(_params(route), "x")
        assert site.ask(site.client._call, method, route, ordinary), route
        for param, bad in product(ordinary, BAD):
            for asked in site.ask(site.client._call, method, route, {**ordinary, param: bad}):
                if asked[0] != method or not _is(route, asked[1]):
                    wrong.append((route, param, bad, asked))
    assert not wrong


def _methods(site: Site, project: str) -> Iterator[tuple[str, Callable, set[tuple[str, str]]]]:
    """Every public method of the client, of a project of that name, and of what they hold, that has routes
    with values in them: its name, itself and those."""
    for owner in (site.client, site.project_type(site.client, project)):
        parts = {"": owner}
        for name, member in inspect.getmembers_static(type(owner)):
            if isinstance(member, property) and not name.startswith("_"):
                parts[f"{name}."] = member.fget(owner)
        for prefix, part in parts.items():
            for name, method in inspect.getmembers(part, inspect.ismethod):
                if type(part).__module__.startswith("visiofirm.sdk") and not name.startswith("_"):
                    routes = routes_in(ast.parse(textwrap.dedent(inspect.getsource(method))))
                    if any(_params(route) for _, route in routes):
                        yield prefix + name, method, routes


def _given(method: Callable, value: str) -> dict[str, str]:
    """``value`` for every argument that has to be given."""
    needed = inspect.signature(method).parameters.values()
    return {
        p.name: value
        for p in needed
        if p.default is p.empty and p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)
    }


def test_every_method_asks_its_own_route_whatever_it_is_given(site):
    """Bad values as the arguments, and as the name of the project."""
    known = _routes(site.folder)
    reached = {}  # what each asks first when given nothing odd, which may be a route of a method it uses
    for label, method, _ in _methods(site, "x"):
        for verb, address in site.ask(method, **_given(method, "x"))[:1]:
            reached[label] = {(way, route) for way, route in known if way == verb and _is(route, address)}
    wrong = []
    for bad in BAD:
        for project, value in ((bad, "x"), ("x", bad)):
            for label, method, routes in _methods(site, project):
                for verb, address in site.ask(method, **_given(method, value))[:1]:
                    if not any(
                        verb == way and _is(route, address)
                        for way, route in routes | reached.get(label, set())
                    ):
                        wrong.append((label, project, value, verb, address))
    assert not wrong
    assert {
        "columns.remove",
        "tasks.remove",
        "class_schema",
        "delete_tag",
        "delete",
        "discard_upload",
    } <= set(reached)
    assert len(reached) > 60


@pytest.mark.parametrize("bad", ["", ".", "..", "a/b"])
def test_a_refused_value_is_named(bad):
    site = Site("blocking")
    with pytest.raises(ValidationFailed, match="class_name") as refused:
        Project(site.client, "Cars").class_schema(bad)
    assert refused.value.context["class_name"] == bad and site.asked == []


def test_a_tag_keeps_its_slashes(site):
    asked = site.ask(site.project_type(site.client, "Cars").delete_tag, "release/1.0")
    assert asked == [("DELETE", "/api/v1/projects/Cars/versions/tags/release%2F1.0")]


@pytest.mark.parametrize(
    "bad",
    [
        "..",
        ".",
        "",
        "a/../..",
        "#x",
        "%2e%2e",
        "%2E",
        "a%2F..%2F..",
        "..\\..",
        "..%5C..",
        "..;x",
        "a\tb",
        "a\n",
    ],
)
def test_a_request_by_hand_keeps_to_its_address(site, bad):
    """``request`` takes a path as it is, so one that would lead elsewhere is refused."""
    assert site.ask(site.client.request, "DELETE", f"/projects/Cars/columns/{bad}") == []
    assert site.ask(site.client.request, "DELETE", f"/projects/{bad}/columns") == []


@pytest.mark.parametrize("name", ["a..b", "...", "Straße", "50%", "#1", "x;y", "C:\\x", "a b", "\N{SNOWMAN}"])
def test_an_honest_name_is_sent(site, name):
    asked = site.ask(site.project_type(site.client, "Cars").class_schema, name)
    assert [(method, unquote(address)) for method, address in asked] == [
        ("GET", f"/api/v1/projects/Cars/classes/{name}/schema")
    ]


def test_a_line_end_in_a_path_by_hand_is_an_error_of_the_sdk():
    with pytest.raises(ValidationFailed, match="URL"):
        Site("blocking").client.request("GET", "/projects/a\nb")


def test_a_request_by_hand_may_have_a_query(site):
    asked = site.ask(site.client.request, "GET", "/projects/a%20b/images?path=../x//y")
    assert asked == [("GET", "/api/v1/projects/a%20b/images")]


def test_only_the_transport_sends():
    """So that ``url`` and ``request`` are all the ways to an address; the sign-in pages are constants."""
    sending = re.compile(r"_http\.\w|\._exchange\(|httpx\.(get|post|put|patch|delete|request|stream)\(")
    found = {
        source.name for source in SOURCES.rglob("*.py") if sending.search(source.read_text(encoding="utf-8"))
    }
    assert found == {"transport.py"}
