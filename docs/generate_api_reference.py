"""Render the REST reference from the application's own OpenAPI document.

Hand-written endpoint tables drift the moment a route changes. This reads the
schema FastAPI generates, so the reference cannot describe an API that does
not exist.

    python docs/generate_api_reference.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

DOCS = Path(__file__).parent
METHOD_ORDER = ["get", "post", "put", "patch", "delete"]


def schema_name(schema: dict) -> str:
    """A readable type for one OpenAPI schema node."""
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if "anyOf" in schema:
        return (
            " | ".join(schema_name(option) for option in schema["anyOf"] if option.get("type") != "null")
            or "null"
        )
    if schema.get("type") == "array":
        return f"{schema_name(schema.get('items', {}))}[]"
    if "enum" in schema:
        return " | ".join(f"`{value}`" for value in schema["enum"])
    return schema.get("type", "object")


def render_parameters(parameters: list[dict]) -> list[str]:
    if not parameters:
        return []
    lines = ["", "| Parameter | In | Required | Type |", "|---|---|---|---|"]
    for parameter in parameters:
        lines.append(
            f"| `{parameter['name']}` | {parameter['in']} | "
            f"{'yes' if parameter.get('required') else 'no'} | "
            f"{schema_name(parameter.get('schema', {}))} |"
        )
    return lines


def render_body(operation: dict) -> list[str]:
    body = operation.get("requestBody")
    if not body:
        return []
    for media, content in body.get("content", {}).items():
        return ["", f"**Body** (`{media}`): `{schema_name(content.get('schema', {}))}`"]
    return []


def render_responses(operation: dict) -> list[str]:
    lines = ["", "| Status | Returns |", "|---|---|"]
    for code, response in sorted(operation.get("responses", {}).items()):
        returns = "—"
        for content in response.get("content", {}).values():
            returns = f"`{schema_name(content.get('schema', {}))}`"
            break
        lines.append(f"| {code} | {returns} |")
    return lines


def render_models(components: dict) -> list[str]:
    lines = ["", "## Models", ""]
    for name, schema in sorted(components.get("schemas", {}).items()):
        lines.append(f"### `{name}`")
        if schema.get("description"):
            lines += ["", schema["description"].strip()]
        properties = schema.get("properties", {})
        if not properties:
            lines += ["", "_No fields._", ""]
            continue
        required = set(schema.get("required", []))
        lines += ["", "| Field | Type | Required | Description |", "|---|---|---|---|"]
        for field, definition in properties.items():
            description = (definition.get("description") or "").replace("\n", " ").strip()
            lines.append(
                f"| `{field}` | {schema_name(definition)} | "
                f"{'yes' if field in required else 'no'} | {description} |"
            )
        lines.append("")
    return lines


def render(document: dict) -> str:
    lines = [
        "# REST API reference",
        "",
        "Generated from the application's OpenAPI schema by",
        "`docs/generate_api_reference.py`. A running instance serves the same",
        "document interactively at `/api/v1/docs`, and the raw schema at",
        "`/api/v1/openapi.json`.",
        "",
        "Every endpoint requires authentication: an API key or a JWT in",
        "`Authorization: Bearer`, or the browser session cookie. See",
        "[Authentication](index.md#authentication).",
        "",
    ]

    by_tag: dict[str, list[tuple[str, str, dict]]] = {}
    for path, operations in document["paths"].items():
        for method, operation in operations.items():
            tag = (operation.get("tags") or ["other"])[0]
            by_tag.setdefault(tag, []).append((path, method, operation))

    lines += ["## Endpoints", ""]
    for tag in sorted(by_tag):
        lines += [f"### {tag.title()}", ""]
        entries = sorted(
            by_tag[tag],
            key=lambda item: (item[0], METHOD_ORDER.index(item[1]) if item[1] in METHOD_ORDER else 9),
        )
        for path, method, operation in entries:
            summary = operation.get("summary") or operation.get("operationId", "")
            lines += [f"#### `{method.upper()} {path}`", "", summary]
            if operation.get("description"):
                lines += ["", operation["description"].strip()]
            lines += render_parameters(operation.get("parameters", []))
            lines += render_body(operation)
            lines += render_responses(operation)
            lines.append("")

    lines += render_models(document.get("components", {}))
    return "\n".join(lines) + "\n"


def main() -> int:
    from fastapi.testclient import TestClient

    import visiofirm.plugins
    from visiofirm import create_app

    # The reference documents the core: an installed plugin must not add its
    # routes to it.
    visiofirm.plugins.entry_points = lambda **_: []
    with TestClient(create_app()) as client:
        document = client.get("/api/v1/openapi.json").json()

    (DOCS / "api" / "openapi.json").write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (DOCS / "api" / "reference.md").write_text(render(document), encoding="utf-8")
    paths = sum(len(ops) for ops in document["paths"].values())
    print(f"docs/api/reference.md: {paths} operations, {len(document['components']['schemas'])} models")
    return 0


if __name__ == "__main__":
    sys.exit(main())
