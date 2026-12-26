"""Tools for a project's schema document and its item fields."""

from __future__ import annotations

import json

from pydantic import TypeAdapter

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm, confirmed
from visiofirm.agent.tools.parameters import PROJECT, parameters
from visiofirm.core.fields import AttributeDef
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.schema_tasks import Strategy
from visiofirm.errors import Conflict, NotFound
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.labels import (
    SchemaUpdate,
)
from visiofirm.services.etags import schema_etag
from visiofirm.services.project_schema import applying, reading

_STRATEGY = TypeAdapter[Strategy](Strategy)


def get_schema(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    version = args.maybe_integer("version")
    doc = reading.read_schema(repo, version=version)
    return ToolResult(data={"schema": doc.model_dump(mode="json", exclude_none=True)})


def _schema_preview(exc: Conflict) -> ToolResult:
    payload = {
        "requires_confirmation": True,
        "applied": False,
        "impact": exc.context.get("impact", []),
        "current_version": exc.context.get("current_version"),
        "strategies": exc.context.get("strategies", ["archive", "map"]),
        "message": exc.detail,
    }
    return ToolResult(
        text=json.dumps(payload, default=str)
        + " Call again with confirm=true and strategy archive or map to apply.",
        data=payload,
    )


def set_schema(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo, body = _schema_wanted(ctx, args)
    return _apply(repo, body, ctx, if_match=args.maybe_text("if_match"))


def _preview_set(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo, body = _schema_wanted(ctx, args)
    return _impact(repo, body, if_match=args.maybe_text("if_match"))


def _schema_wanted(ctx: ToolContext, args: Arguments) -> tuple[ProjectRepository, SchemaUpdate]:
    raw = args.get("document")
    if raw is None:
        raw = args.only("media", "setup_type", "tasks", "fields", "columns", "field_weights")
    document = ProjectSchemaDocument.model_validate(raw)
    repo = ctx.project(args, write=True, action="admin")
    body = SchemaUpdate(
        document=document,
        dry_run=args.flag("dry_run"),
        confirm=confirmed(args),
        strategy=(args.maybe("strategy", _STRATEGY) or "archive"),
        note=args.maybe_text("note"),
    )
    return repo, body


def _impact(repo: ProjectRepository, body: SchemaUpdate, *, if_match: str | None) -> ToolResult:
    """What the change would touch, for whoever is asked about it."""
    tried = applying.apply_schema(repo, body.model_copy(update={"dry_run": True}), if_match=if_match)
    impact = [item.model_dump(mode="json") for item in tried.impact]
    found = {"dry_run": True, "impact": impact, "schema_version": tried.schema_version}
    return ToolResult(text=f"Dry run (change the schema): {json.dumps(found)}. Nothing changed.", data=found)


def _apply(
    repo: ProjectRepository, body: SchemaUpdate, ctx: ToolContext, *, if_match: str | None
) -> ToolResult:
    """Apply the change; one that touches data and is not confirmed answers with its impact."""
    try:
        result = applying.apply_schema(repo, body, if_match=if_match, user_id=ctx.user.id, jobs=ctx.jobs)
    except Conflict as exc:
        if body.confirm:
            raise
        return _schema_preview(exc)
    return ToolResult(data=result.model_dump(mode="json", exclude_none=True))


def add_field(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo, body, tag = _with_field(ctx, args)
    return _apply(repo, body, ctx, if_match=tag)


def _preview_add(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo, body, tag = _with_field(ctx, args)
    return _impact(repo, body, if_match=tag)


def _with_field(ctx: ToolContext, args: Arguments) -> tuple[ProjectRepository, SchemaUpdate, str]:
    """The schema with the field in it, and the tag of the one it was made from."""
    repo = ctx.project(args, write=True, action="admin")
    raw = args.get("field")
    if raw is None:
        raw = args.without("project", "confirm", "strategy", "note", "position")
    field = AttributeDef.model_validate(raw)
    doc = reading.read_schema(repo)
    fields = [existing for existing in doc.fields if existing.key != field.key]
    index = len(fields) if args.maybe_text("position") is None else max(0, args.integer("position"))
    fields.insert(index, field)
    body = SchemaUpdate(
        document=doc.model_copy(update={"fields": fields}),
        confirm=confirmed(args),
        strategy=(args.maybe("strategy", _STRATEGY) or "archive"),
        note=args.maybe_text("note"),
    )
    return repo, body, schema_etag(doc.version)


def delete_field(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    key = args.text("key")
    doc = reading.read_schema(repo)
    kept = [field for field in doc.fields if field.key != key]
    if len(kept) == len(doc.fields):
        raise NotFound("No such field", field=key, known=[field.key for field in doc.fields])
    document = doc.model_copy(update={"fields": kept})

    def apply(*, dry_run: bool) -> JSON:
        note = f"field deleted: {key}"
        body = SchemaUpdate(document=document, note=note, dry_run=dry_run, confirm=not dry_run)
        result = applying.apply_schema(
            repo, body, if_match=schema_etag(doc.version), user_id=ctx.user.id, jobs=ctx.jobs
        )
        return {
            "field": key,
            "impact": [item.model_dump(mode="json") for item in result.impact],
            "schema_version": result.schema_version,
        }

    return confirm(
        args,
        lambda: apply(dry_run=True),
        lambda: apply(dry_run=False),
        f"delete field {key}",
        rehearsed=False,
    )


TOOLS: list[Tool] = [
    Tool(
        "get_schema",
        "The project's schema document (project.json): tasks with their classes and object attributes, "
        "item fields, custom columns and field weights; optionally a past version.",
        parameters(["project"], project=PROJECT, version={"type": "integer", "minimum": 1}),
        get_schema,
    ),
    Tool(
        "set_schema",
        "Replace the project's schema document (tasks, item fields, columns). Use dry_run=true to draft a "
        "schema for review without saving. Destructive changes return an impact preview; resend with "
        "confirm=true and strategy archive or map to apply.",
        parameters(
            ["project"],
            project=PROJECT,
            document={
                "type": "object",
                "description": "project.json: {tasks: [...], fields: [...], columns: [...], field_weights: {...}}.",
            },
            tasks={"type": "array", "description": "Shorthand for document.tasks."},
            fields={"type": "array", "description": "Shorthand for document.fields (item fields)."},
            columns={"type": "array", "description": "Shorthand for document.columns (custom columns)."},
            field_weights={"type": "object", "description": "Shorthand for document.field_weights."},
            dry_run={
                "type": "boolean",
                "description": "Preview only: validate and report the impact, change nothing.",
            },
            confirm={"type": "boolean", "description": "Apply a destructive change."},
            strategy={"type": "string", "enum": ["archive", "map"], "description": "How to treat old data."},
            note={"type": "string", "description": "Version note."},
            if_match={"type": "string", "description": "The version from get_schema."},
        ),
        set_schema,
        scope="write",
        preview=_preview_set,
        unasked=False,
        only_looks="dry_run",
    ),
    Tool(
        "add_field",
        "Add (or replace) one item field on the project: a typed value per image/video per set. Types: "
        "number, count, text, choice/select, multi, boolean/bool, rating, date, datetime; options include "
        "required, min/max, pattern, show_if, group, hotkey, default_from, derive (count from an event task).",
        parameters(
            ["project", "field"],
            project=PROJECT,
            field={
                "type": "object",
                "description": "A field definition: {key, type, options?, required?, ...}",
            },
            position={"type": "integer", "minimum": 0, "description": "Its place, from 0; last by default."},
            confirm={"type": "boolean"},
            strategy={"type": "string", "enum": ["archive", "map"]},
        ),
        add_field,
        scope="write",
        preview=_preview_add,
        unasked=False,
    ),
    Tool(
        "delete_field",
        "Remove an item field from the project. Answers already given stay archived with the schema version "
        "that had it; the dry run says how many there are.",
        parameters(
            ["project", "key"],
            project=PROJECT,
            key={"type": "string", "description": "The field's key."},
            strategy={"type": "string", "enum": ["archive", "map"], "description": "How to treat old data."},
        ),
        delete_field,
        scope="write",
        destructive=True,
    ),
]
