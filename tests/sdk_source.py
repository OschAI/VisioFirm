"""What the parity tests read of the SDK and of the API: its classes, their methods and arguments, and the routes."""

from __future__ import annotations

import ast
import inspect
import textwrap
from pathlib import Path

import visiofirm
import visiofirm.sdk
from visiofirm.schemas import Preferences
from visiofirm.sdk import Admin, Client, Job, Project
from visiofirm.sdk._sync.account import MyShortcuts
from visiofirm.sdk._sync.fields import Columns, Fields
from visiofirm.sdk._sync.tasks import Tasks
from visiofirm.sdk._sync.webhooks import Webhooks

ROOT = Path(__file__).resolve().parents[1]
CLASSES = (Client, MyShortcuts, Admin, Project, Tasks, Fields, Columns, Webhooks, Job)
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}

# Why neither a tool nor a command takes it.
WAITS = "how often the client asks; the tool waits on the server"


def api_operations() -> dict[tuple[str, str], dict]:
    document = visiofirm.create_app().openapi()
    return {
        (method.upper(), path.removeprefix("/api/v1")): operation
        for path, operations in document["paths"].items()
        if path.startswith("/api/v1/")
        for method, operation in operations.items()
    }


def routes_in(tree: ast.AST) -> set[tuple[str, str]]:
    """Every (method, route) pair written as adjacent literals in a call."""
    found: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        values = [a.value if isinstance(a, ast.Constant) else None for a in node.args]
        for method, route in zip(values, values[1:]):
            if method in METHODS and isinstance(route, str) and route.startswith("/"):
                found.add((method, route))
    return found


def public_members(cls: type) -> dict[str, object]:
    """A class's public methods and properties, without those pydantic gives an answer's record."""
    return {
        name: member
        for base in reversed(cls.__mro__)
        if base.__module__.startswith("visiofirm.sdk") and base.__module__ != "visiofirm.sdk.models"
        for name, member in vars(base).items()
        if not name.startswith(("_", "model_"))
        and (callable(member) or isinstance(member, property | classmethod))
    }


def arguments_of(member: object) -> dict[str, bool]:
    """A method's arguments; ``**`` stands for any keyword. A property has none."""
    if isinstance(member, property):
        return {}
    function = member.__func__ if isinstance(member, classmethod) else member
    parameters = list(inspect.signature(function).parameters.values())[1:]  # not self, or cls
    return {"**" if p.kind is p.VAR_KEYWORD else p.name: True for p in parameters}


def any_keyword_routes() -> dict[str, tuple[str, str]]:
    """The public methods that take any keyword (``**changes``), and the route each sends them to."""
    found = {}
    for cls in CLASSES:
        for name, member in public_members(cls).items():
            if arguments_of(member).get("**"):
                routes = routes_in(ast.parse(textwrap.dedent(inspect.getsource(member))))
                found |= {f"{cls.__name__}.{name}": route for route in routes}
    return found


def body_of(route: tuple[str, str]) -> dict:
    """The schema of a route's JSON body. The preferences' is plain JSON there: its service validates it."""
    if route == ("PATCH", "/me/preferences"):
        return Preferences.model_json_schema()
    body = api_operations()[route]["requestBody"]["content"]["application/json"]["schema"]
    return visiofirm.create_app().openapi()["components"]["schemas"][body["$ref"].rsplit("/", 1)[-1]]
