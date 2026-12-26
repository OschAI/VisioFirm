"""Every route, and each of its options (query, body, form or ``If-Match``), has an SDK method, or a reason below.

The SDK names each route by the API's own template (``"GET",
"/projects/{name}/images/page"``), so the routes it calls are read straight
from its source, and each is checked against the OpenAPI document.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from sdk_source import any_keyword_routes, api_operations, body_of, routes_in

import visiofirm
import visiofirm.sdk
from visiofirm.sdk._shared import Where

CEREMONY = "a passkey is made by the browser's WebAuthn dialogue; the SDK lists, renames and removes them"
EDITOR = "keeps the click model warm while an editor is open; segment() loads it when called"
IN_ADDRESS = "the SDK names the class in the body, as an address cannot hold every name"

# Routes a script has no use for, and why.
NO_SDK_METHOD: dict[tuple[str, str], str] = {
    ("POST", "/me/passkeys"): CEREMONY,
    ("POST", "/me/passkeys/options"): CEREMONY,
    ("POST", "/projects/{name}/images/{filename}/segment/prepare"): EDITOR,
    ("POST", "/segment/heartbeat"): EDITOR,
    ("POST", "/segment/release"): EDITOR,
    (
        "GET",
        "/projects/{name}/exports/{token}/{filename}",
    ): "the link export_dataset gives an agent; export() streams",
    ("POST", "/client-errors"): "the browser's own error reporter",
    ("GET", "/projects/{name}/videos/{video_id}/frames/{frame_number}/picture"): "for the editor",
    ("POST", "/projects/{name}/classes/{class_name}/rename"): IN_ADDRESS,
    ("DELETE", "/projects/{name}/classes/{class_name}"): IN_ADDRESS,
}
# Options of a route its SDK method does not take, and why.
NO_SDK_OPTION: dict[tuple[str, str, str], str] = {
    (
        "POST",
        "/projects/{name}/images/archive",
        "dry_run",
    ): "shared with the deletion's body; a download changes nothing",
    ("POST", "/projects/{name}/images/{filename}/segment", "client"): EDITOR,
    (
        "POST",
        "/uploads/{upload_id}/files",
        "checksum",
    ): "each chunk's own request already fails when it is cut short, and a missing one is refused",
    ("GET", "/jobs/{job_id}", "wait"): "Job.wait and Job.events poll, so a lost connection loses nothing",
    **{
        ("GET", route, "sort"): "an earlier spelling of order, which images() takes"
        for route in ("/projects/{name}/images/page", "/projects/{name}/images/position")
    },
    **{
        ("GET", "/projects/{name}/images", option): "sample() draws at random; images() pages the rest"
        for option in ("after", "columns", "limit", "offset", "order", "sort")
    },
}

# Options a method sends without naming them: a Box3D's own fields, the project or
# organisation a webhooks object was opened for, and the keys a shortcuts method takes by action.
BUILT_ELSEWHERE = {
    *(
        ("POST", "/projects/{name}/scenes/{filename}/fit-box", option)
        for option in ("cx", "cy", "cz", "length", "width", "height", "yaw", "pitch", "roll")
    ),
    *(
        (method, route, option)
        for method, route in (("GET", "/webhooks"), ("POST", "/webhooks"), ("GET", "/deliveries"))
        for option in ("project", "org")
    ),
    *((method, "/me/shortcuts", "shortcuts") for method in ("PUT", "PATCH")),
}


def _sdk_routes() -> set[tuple[str, str]]:
    """Every route the SDK calls, anywhere in visiofirm/sdk."""
    sources = Path(visiofirm.sdk.__file__).parent.rglob("*.py")
    return set().union(*(routes_in(ast.parse(source.read_text(encoding="utf-8"))) for source in sources))


def test_every_route_has_an_sdk_method():
    operations, called = api_operations(), _sdk_routes()
    missing = sorted(set(operations) - called - set(NO_SDK_METHOD))
    assert not missing, f"API routes with no SDK method (add one, or say why in NO_SDK_METHOD): {missing}"
    assert not sorted(called - set(operations)), "the SDK calls routes the API does not have"
    assert not sorted(set(NO_SDK_METHOD) - set(operations)), "NO_SDK_METHOD names routes that are gone"
    assert not sorted(set(NO_SDK_METHOD) & called), "NO_SDK_METHOD names routes the SDK now calls"


def _fields(schema: dict, schemas: dict) -> set[str]:
    """The properties of a request body, those of each alternative together."""
    if "$ref" in schema:
        return _fields(schemas[schema["$ref"].rsplit("/", 1)[-1]], schemas)
    if "anyOf" in schema:
        return set().union(*(_fields(option, schemas) for option in schema["anyOf"]))
    return set(schema.get("properties", {}))


# The helpers that build a request, and the options their typed mappings carry.
HELPERS = {
    node.name: node
    for node in ast.walk(
        ast.parse((Path(visiofirm.sdk.__file__).parent / "_shared.py").read_text(encoding="utf-8"))
    )
    if isinstance(node, ast.FunctionDef)
}


def _names(function: ast.AST, *, helpers: bool = True) -> set[str]:
    """Every name and string in a method, and in the helpers it builds its request with."""
    found: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
        elif isinstance(node, ast.arg | ast.keyword) and node.arg is not None:
            found.add(node.arg)
        elif isinstance(node, ast.Name):
            found.add(node.id)
            if helpers and node.id in HELPERS:
                found |= _names(HELPERS[node.id], helpers=False)
    if "where_of" in found:
        found |= set(Where.__annotations__)
    return found


def _options(operation: dict, schemas: dict) -> set[str]:
    """What a route takes: its query, its ``If-Match``, and the fields of its JSON or form body."""
    named = {p["name"] for p in operation.get("parameters", ()) if p["in"] == "query"}
    if any(p["name"].lower() == "if-match" for p in operation.get("parameters", ())):
        named.add("If-Match")
    for body in operation.get("requestBody", {}).get("content", {}).values():
        named |= _fields(body["schema"], schemas)
    return named


def _sdk_functions() -> list[ast.FunctionDef]:
    """The blocking client's functions, wherever they are; the async one is its twin."""
    folder = Path(visiofirm.sdk.__file__).parent
    trees = [
        ast.parse(p.read_text(encoding="utf-8"))
        for p in sorted(folder.rglob("*.py"))
        if folder / "_async" not in p.parents
    ]
    return [node for tree in trees for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]


def test_every_option_of_a_route_is_in_its_sdk_method():
    """Each query parameter, header, body and form field has a keyword; a method taking any
    (``**changes``) sends what it is given, and its route then refuses what it does not know."""
    schemas = visiofirm.create_app().openapi()["components"]["schemas"]
    taken: dict[tuple[str, str], set[str]] = {}
    for function in _sdk_functions():
        for route in routes_in(function):
            taken.setdefault(route, set()).update(_names(function))
    any_keyword = set(any_keyword_routes().values())
    missing = []
    for route, operation in api_operations().items():
        if route in NO_SDK_METHOD:
            continue
        if route in any_keyword:
            assert body_of(route).get("additionalProperties") is False, f"{route} drops what it does not know"
            continue
        missing += [(*route, option) for option in sorted(_options(operation, schemas) - taken[route])]
    excused = set(NO_SDK_OPTION) | BUILT_ELSEWHERE
    assert not sorted(set(missing) - excused), "options with no SDK keyword (add one, or explain it)"
    assert not sorted(excused - set(missing)), "NO_SDK_OPTION or BUILT_ELSEWHERE names options now taken"


def test_operation_ids_are_the_function_names():
    ids = [operation["operationId"] for operation in api_operations().values()]
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)
    assert all(re.fullmatch(r"[a-z][a-z0-9_]*", i) for i in ids), [i for i in ids if not i.islower()]


def test_every_route_documents_the_error_envelope():
    for (method, path), operation in api_operations().items():
        for status in ("401", "404", "422"):
            schema = operation["responses"][status]["content"]["application/json"]["schema"]
            assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, (method, path, status)
