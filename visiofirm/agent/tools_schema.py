"""Agent tools for fields, metadata, timeline items, custom columns, schema versions and templates."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, get_args

from visiofirm.agent.tools import (
    JSON,
    PROJECT,
    UP_AXIS,
    UPLOAD,
    Tool,
    ToolContext,
    ToolResult,
    _confirm,
    _obj,
    confirmed,
)
from visiofirm.db.repository import ImageFilter, ProjectRepository
from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.fields import AttributeDef
from visiofirm.schema import service as schema_service
from visiofirm.schema.document import ColumnFormat, ProjectSchemaDocument
from visiofirm.schemas import (
    ColumnCreate,
    ColumnUpdate,
    ItemMetaPatch,
    ItemResponseSave,
    ItemsMetaIn,
    SchemaUpdate,
    TemplateCreate,
)
from visiofirm.services import columns as columns_service
from visiofirm.services import responses as responses_service
from visiofirm.services import templates as templates_service

ITEM_ID = {
    "type": "integer",
    "minimum": 1,
    "description": "Item id: image id, or video id on a video project.",
}
SET = {"type": "integer", "minimum": 0, "description": "0 for the final answer; an annotation set id."}


def get_schema(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    version = int(args["version"]) if args.get("version") is not None else None
    doc = schema_service.read_schema(repo, version=version)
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


def set_schema(ctx: ToolContext, args: JSON) -> ToolResult:
    dry_run = bool(args.get("dry_run", False))
    raw = args.get("document")
    if raw is None:
        raw = {
            key: args[key]
            for key in ("media", "setup_type", "tasks", "fields", "columns", "field_weights")
            if key in args
        }
    document = ProjectSchemaDocument.model_validate(raw)
    repo = ctx.project(args, write=not dry_run, action="admin" if not dry_run else None)
    body = SchemaUpdate(
        document=document,
        dry_run=dry_run,
        confirm=confirmed(args),
        strategy=args.get("strategy", "archive"),
        note=args.get("note"),
    )
    try:
        result = schema_service.apply_schema(
            repo, body, user_id=ctx.user.id, jobs=ctx.jobs if not dry_run else None
        )
    except Conflict as exc:
        if confirmed(args):
            raise
        return _schema_preview(exc)
    return ToolResult(data=result.model_dump(mode="json", exclude_none=True))


def list_templates(ctx: ToolContext, args: JSON) -> ToolResult:
    if args.get("key"):
        found = templates_service.get_template(str(args["key"]), user_id=ctx.user.id)
        return ToolResult(data={"template": found.model_dump(mode="json", exclude_none=True)})
    found = templates_service.list_templates(ctx.user.id)
    return ToolResult(
        data={"templates": [template.model_dump(mode="json", exclude_none=True) for template in found]}
    )


def save_template(ctx: ToolContext, args: JSON) -> ToolResult:
    source = ctx.project(args, write=True) if args.get("project") else None
    body = TemplateCreate.model_validate(
        {key: value for key, value in args.items() if key != "project" or value is not None}
    )
    made = templates_service.create_template(body, user_id=ctx.user.id, source_repo=source)
    return ToolResult(data=made.model_dump(mode="json", exclude_none=True))


def delete_template(ctx: ToolContext, args: JSON) -> ToolResult:
    key = str(args["key"])

    def preview() -> JSON:
        found = templates_service.get_template(key, user_id=ctx.user.id)
        return {"would_delete": {"key": found.key, "name": found.name}}

    def act() -> JSON:
        templates_service.delete_template(key, user_id=ctx.user.id)
        return {"deleted_template": key}

    return _confirm(args, preview, act, "delete a template")


def create_project_from_template(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1.projects import create_project as create
    from visiofirm.db.accounts import get_account_store
    from visiofirm.schemas import ProjectCreate

    body = ProjectCreate.model_validate({"classes": [], **args})
    detail = create(body, ctx.user, get_account_store(), ctx.require_jobs())
    return ToolResult(data=detail.model_dump(mode="json"))


def _apply_document(
    repo: ProjectRepository, document: ProjectSchemaDocument, args: JSON, ctx: ToolContext
) -> ToolResult:
    body = SchemaUpdate(
        document=document,
        confirm=confirmed(args),
        strategy=args.get("strategy", "archive"),
        note=args.get("note"),
    )
    try:
        result = schema_service.apply_schema(repo, body, user_id=ctx.user.id, jobs=ctx.jobs)
    except Conflict as exc:
        if confirmed(args):
            raise
        return _schema_preview(exc)
    return ToolResult(data=result.model_dump(mode="json", exclude_none=True))


def add_field(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    raw = args.get("field")
    if raw is None:
        raw = {
            key: value
            for key, value in args.items()
            if key not in ("project", "confirm", "strategy", "note", "position")
        }
    field = AttributeDef.model_validate(raw)
    doc = schema_service.build_document(repo)
    fields = [existing for existing in doc.fields if existing.key != field.key]
    index = len(fields) if args.get("position") is None else max(0, int(args["position"]))
    fields.insert(index, field)
    return _apply_document(repo, doc.model_copy(update={"fields": fields}), args, ctx)


def delete_field(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    key = str(args["key"])
    doc = schema_service.build_document(repo)
    kept = [field for field in doc.fields if field.key != key]
    if len(kept) == len(doc.fields):
        raise NotFound("No such field", field=key, known=[field.key for field in doc.fields])
    document = doc.model_copy(update={"fields": kept})

    def apply(**how: bool) -> JSON:
        body = SchemaUpdate(document=document, note=f"field deleted: {key}", **how)
        result = schema_service.apply_schema(repo, body, user_id=ctx.user.id, jobs=ctx.jobs)
        return {
            "field": key,
            "impact": [item.model_dump(mode="json") for item in result.impact],
            "schema_version": result.schema_version,
        }

    return _confirm(
        args, lambda: apply(dry_run=True), lambda: apply(confirm=True), f"delete field {key}", rehearsed=False
    )


def add_column(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    raw = args.get("column")
    if raw is None:
        raw = {
            key: value for key, value in args.items() if key not in ("project", "confirm", "strategy", "note")
        }
    body = ColumnCreate.model_validate(raw)
    created = columns_service.create_column(repo, body)
    schema_service.record_change(repo, note=f"column added: {created.key}", created_by=ctx.user.id)
    job_id = columns_service.schedule_recompute(ctx.jobs, repo, [created.key])
    return ToolResult(data={"column": created.model_dump(mode="json"), "recompute_job_id": job_id})


def update_column(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    key = str(args["key"])
    body = ColumnUpdate.model_validate({k: v for k, v in args.items() if k not in ("project", "key")})
    if not body.model_fields_set:
        raise ValidationFailed("Give something to change on the column", column=key)
    updated, redefined = columns_service.update_column(repo, key, body)
    schema_service.record_change(repo, note=f"column updated: {key}", created_by=ctx.user.id)
    job_id = columns_service.schedule_recompute(ctx.jobs, repo, [key] if redefined else [])
    return ToolResult(data={"column": updated.model_dump(mode="json"), "recompute_job_id": job_id})


def delete_column(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    key = str(args["key"])
    found = next((c for c in columns_service.list_columns(repo) if c.key == key), None)
    if found is None:
        raise NotFound("No such column", column=key)

    def act() -> JSON:
        columns_service.delete_column(repo, key)
        schema_service.record_change(repo, note=f"column deleted: {key}", created_by=ctx.user.id)
        return {"deleted_column": key}

    return _confirm(
        args, lambda: {"would_delete": found.model_dump(mode="json")}, act, f"delete column {key}"
    )


def get_response(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    found = responses_service.get_response(
        repo, int(args["item_id"]), set_id=int(args.get("set", 0)), user_id=ctx.user.id
    )
    return ToolResult(data=found.model_dump(mode="json", exclude_none=True))


def write_response(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=not args.get("validate_only"))
    payload = {
        key: args[key]
        for key in ("values", "events", "segments", "schema_version", "origin", "confidence", "run_id")
        if key in args
    }
    body = ItemResponseSave.model_validate(payload)
    set_id = int(args.get("set", 0))
    if args.get("validate_only"):
        validation = responses_service.validate_response(
            repo, int(args["item_id"]), body, set_id=set_id, user_id=ctx.user.id
        )
        return ToolResult(data=validation.model_dump(mode="json"))
    found = responses_service.save_response(
        repo,
        int(args["item_id"]),
        body,
        set_id=set_id,
        if_match=args.get("if_match"),
        draft=bool(args.get("draft", False)),
        user_id=ctx.user.id,
    )
    return ToolResult(data=found.model_dump(mode="json", exclude_none=True))


def set_meta(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True)
    if args.get("items"):
        entries = args["items"]
        if isinstance(entries, Mapping):
            entries = [{"filename": name, "meta": meta} for name, meta in entries.items()]
        body = ItemsMetaIn.model_validate({"items": entries, "merge": bool(args.get("merge", True))})
        applied = responses_service.bulk_meta(repo, body)
        return ToolResult(data=applied.model_dump(mode="json"))
    if args.get("item_id") is None:
        raise ValidationFailed("Give item_id and meta, or items")
    patch = ItemMetaPatch.model_validate(
        {"meta": args.get("meta") or {}, "replace": bool(args.get("replace", False))}
    )
    out = responses_service.patch_meta(repo, int(args["item_id"]), patch)
    return ToolResult(data=out.model_dump(mode="json", exclude_none=True))


_FILTER_FIELDS = (
    "annotated",
    "predicted",
    "reviewed",
    "has_class",
    "min_confidence",
    "max_confidence",
    "min_boxes",
    "max_boxes",
    "flagged",
    "origin",
    "search",
    "text",
    "status",
    "stage",
)


def _parse_col_filter(expression: str) -> tuple[str, str, str]:
    from visiofirm.api.v1.media import _parse_column_filter

    return _parse_column_filter(expression)


def _video_matches(values: Mapping[str, Any], filters: list[tuple[str, str, str]]) -> bool:
    for key, op, raw in filters:
        value = values.get(key)
        num = value.num if value is not None else None
        text = value.text if value is not None else None
        if op == "exists":
            wanted = raw.strip().lower() in ("1", "true", "yes")
            if (num is not None or text is not None) != wanted:
                return False
            continue
        if op in ("gte", "gt", "lte", "lt"):
            try:
                target = float(raw)
            except ValueError:
                return False
            if num is None:
                return False
            if op == "gte" and not num >= target:
                return False
            if op == "gt" and not num > target:
                return False
            if op == "lte" and not num <= target:
                return False
            if op == "lt" and not num < target:
                return False
            continue
        if op == "contains":
            if text is None or raw.lower() not in text.lower():
                return False
            continue
        wanted_values = (
            [part.strip() for part in raw.split(",")] if op == "in" or (op == "eq" and "," in raw) else [raw]
        )
        if num is not None:
            try:
                numbers = {float(part) for part in wanted_values}
            except ValueError:
                matched = text in wanted_values
            else:
                matched = num in numbers
        else:
            matched = text in wanted_values
        if op == "ne":
            if matched:
                return False
        elif not matched:
            return False
    return True


def query_items(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    where = dict(args.get("where") or {})
    column_filters: list[tuple[str, str, str]] = []
    plain: dict[str, Any] = {}
    for key, value in where.items():
        if key.startswith("col."):
            column_filters.append(_parse_col_filter(f"{key}={value}"))
        elif key in _FILTER_FIELDS:
            plain[key] = value
    order = str(args.get("order", "id"))
    columns = args.get("columns")
    column_keys = list(columns) if columns is not None else None
    limit = min(int(args.get("limit", 50)), 500)
    offset = int(args.get("offset", 0))
    if repo.setup_type.media == "video":
        from sqlalchemy import select

        from visiofirm.db.engine import connection
        from visiofirm.db.tables import video as video_table

        if plain:
            raise ValidationFailed(
                "Video item queries support custom-column filters only (col.<key>)",
                filters=sorted(plain),
            )
        with connection() as conn:
            rows = (
                conn.execute(
                    select(video_table)
                    .where(video_table.c.project_id == repo.project_id)
                    .order_by(video_table.c.id)
                )
                .mappings()
                .all()
            )
        ids = [int(row["id"]) for row in rows]
        known_columns = {column.key for column in columns_service.list_columns(repo)}
        for key, _op, _raw in column_filters:
            if key not in known_columns:
                raise ValidationFailed("Unknown column", column=key)
        if order.startswith(("col:", "-col:", "col:-")):
            sort_key = order.split(":", 1)[1].lstrip("-")
            if sort_key not in known_columns:
                raise ValidationFailed("Unknown column", column=sort_key)
        # Load every column before filtering/sorting; requested columns only
        # narrow what is returned, not what the filter and sort can see.
        all_values = columns_service.values_for_videos(repo, ids, None)
        kept = []
        for row in rows:
            item_values = all_values.get(int(row["id"]), {})
            if not _video_matches(item_values, column_filters):
                continue
            shown = (
                item_values
                if column_keys is None
                else {key: item_values[key] for key in column_keys if key in item_values}
            )
            kept.append(
                {
                    "id": int(row["id"]),
                    "video": row["name"],
                    "duration": row["duration"],
                    "fps": row["fps"],
                    "frame_count": row["frame_count"],
                    "columns": {key: {"num": value.num, "text": value.text} for key, value in shown.items()},
                }
            )
        if order.startswith(("col:", "-col:", "col:-")):
            descending = order.startswith("-") or order.startswith("col:-")
            sort_key = order.split(":", 1)[1].lstrip("-")

            def value_of(item: dict[str, Any]) -> Any:
                entry = item["columns"].get(sort_key, {})
                return entry.get("num") if entry.get("num") is not None else entry.get("text")

            present = [item for item in kept if value_of(item) is not None]
            absent = [item for item in kept if value_of(item) is None]
            present.sort(key=lambda item: (value_of(item), item["id"]), reverse=descending)
            kept = present + absent
        total = len(kept)
        return ToolResult(data={"total": total, "items": kept[offset : offset + limit]})

    filters = ImageFilter(**plain, columns=tuple(column_filters))
    rows = repo.image_page(filters, order=order, offset=offset, limit=limit)
    total = repo.count_images(filters)
    values = columns_service.values_for_images(repo, [row.image_id for row in rows], column_keys)
    items = []
    for row in rows:
        from pathlib import Path

        item_values = values.get(row.image_id, {})
        items.append(
            {
                "id": row.image_id,
                "image": Path(row.path).name,
                "annotated": row.annotated,
                "predicted": row.predicted,
                "reviewed": row.reviewed,
                "columns": {
                    key: {"num": value.num, "text": value.text} for key, value in item_values.items()
                },
            }
        )
    return ToolResult(data={"total": total, "items": items})


SCHEMA_TOOLS: list[Tool] = [
    Tool(
        "get_schema",
        "The project's schema document (project.json): tasks with their classes and object attributes, "
        "item fields, custom columns and field weights; optionally a past version.",
        _obj(["project"], project=PROJECT, version={"type": "integer", "minimum": 1}),
        get_schema,
    ),
    Tool(
        "set_schema",
        "Replace the project's schema document (tasks, item fields, columns). Use dry_run=true to draft a "
        "schema for review without saving. Destructive changes return an impact preview; resend with "
        "confirm=true and strategy archive or map to apply.",
        _obj(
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
        ),
        set_schema,
        scope="write",
    ),
    Tool(
        "add_field",
        "Add (or replace) one item field on the project: a typed value per image/video per set. Types: "
        "number, count, text, choice/select, multi, boolean/bool, rating, date, datetime; options include "
        "required, min/max, pattern, show_if, group, hotkey, default_from, derive (count from an event task).",
        _obj(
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
    ),
    Tool(
        "add_column",
        "Add a custom grid column (at most 10 per project). Sources: item field, metadata key, count per task "
        "and class, task/field agreement, aggregate over objects or events, prediction stat. Its values are "
        "computed for existing items by a background job.",
        _obj(
            ["project", "column"],
            project=PROJECT,
            column={
                "type": "object",
                "description": "A column definition: {name, source: {type: field|meta|count|agreement|aggregate|prediction, ...}, key?, format?, show_in_editor?}.",
            },
        ),
        add_column,
        scope="write",
    ),
    Tool(
        "delete_field",
        "Remove an item field from the project. Answers already given stay archived with the schema version "
        "that had it; the dry run says how many there are.",
        _obj(
            ["project", "key"],
            project=PROJECT,
            key={"type": "string", "description": "The field's key."},
            strategy={"type": "string", "enum": ["archive", "map"], "description": "How to treat old data."},
        ),
        delete_field,
        scope="write",
        destructive=True,
    ),
    Tool(
        "update_column",
        "Change a custom column: its name, source, format, place or where it shows. A new source or format "
        "recomputes its values in the background.",
        _obj(
            ["project", "key"],
            project=PROJECT,
            key={"type": "string", "description": "The column's key, from get_schema."},
            name={"type": "string"},
            source={"type": "object", "description": "As add_column takes it."},
            format={"type": "string", "enum": list(get_args(ColumnFormat))},
            position={"type": "integer", "minimum": 0},
            sortable={"type": "boolean"},
            filterable={"type": "boolean"},
            show_in_grid={"type": "boolean"},
            show_in_editor={"type": "boolean"},
        ),
        update_column,
        scope="write",
    ),
    Tool(
        "delete_column",
        "Delete a custom column and its values; what they were computed from stays.",
        _obj(["project", "key"], project=PROJECT, key={"type": "string"}),
        delete_column,
        scope="write",
        destructive=True,
    ),
    Tool(
        "get_response",
        "One item's answers: item field values and, on video, timeline events and segments.",
        _obj(["project", "item_id"], project=PROJECT, item_id=ITEM_ID, set=SET),
        get_response,
    ),
    Tool(
        "write_response",
        "Write an item's answers (fields, and on video events/segments); validated against the schema and "
        "ETag-checked. With validate_only=true, only validate and return blocking/warning issues.",
        _obj(
            ["project", "item_id"],
            project=PROJECT,
            item_id=ITEM_ID,
            set=SET,
            values={"type": "object", "description": "Item field values keyed by field key."},
            events={
                "type": "array",
                "items": {"type": "object"},
                "description": "Video events: {label, frame, values?, task?}.",
            },
            segments={
                "type": "array",
                "items": {"type": "object"},
                "description": "Video segments: {label, frame, end_frame, values?, task?}.",
            },
            draft={"type": "boolean", "description": "Allow missing required fields and count mismatches."},
            validate_only={"type": "boolean", "description": "Validate without saving."},
            if_match={"type": "string"},
            schema_version={"type": "integer"},
            origin={"type": "string"},
            confidence={"type": "number"},
            run_id={"type": "string"},
        ),
        write_response,
        scope="write",
    ),
    Tool(
        "set_meta",
        "Set read-only item metadata (device, site, shift...): one item with item_id and meta, or many by "
        "filename with items={filename: {...}}. Null removes a key; merge=false replaces.",
        _obj(
            ["project"],
            project=PROJECT,
            item_id=ITEM_ID,
            meta={"type": "object"},
            replace={"type": "boolean"},
            items={"type": "object", "description": "Filename -> metadata object."},
            merge={"type": "boolean"},
        ),
        set_meta,
        scope="write",
    ),
    Tool(
        "query_items",
        "Query the project's items with custom column filters and sorting: where={'col.pedestrians__gte': 2}, "
        "order='-col:vehicles', columns=['pedestrians', 'cases_placed'].",
        _obj(
            ["project"],
            project=PROJECT,
            where={"type": "object", "description": "Filters: col.<key>[__op]=value, or image filters."},
            order={"type": "string", "description": "id, name, or col:<key> / -col:<key>."},
            columns={"type": "array", "items": {"type": "string"}},
            limit={"type": "integer", "minimum": 1, "maximum": 500},
            offset={"type": "integer", "minimum": 0},
        ),
        query_items,
    ),
    Tool(
        "list_templates",
        "List the built-in project.json templates (Driving scenes, Retail shelf audit, Medical study, Street "
        "multimodal, Count events in a video) and saved custom templates; pass key for one template.",
        _obj(key={"type": "string"}),
        list_templates,
    ),
    Tool(
        "save_template",
        "Save a template from a project's schema (project=) or a project.json document.",
        _obj(
            ["name"],
            name={"type": "string"},
            description={"type": "string"},
            project=PROJECT,
            key={"type": "string"},
            document={"type": "object"},
        ),
        save_template,
        scope="write",
    ),
    Tool(
        "delete_template",
        "Delete a saved custom template (built-in templates cannot be deleted).",
        _obj(["key"], key={"type": "string"}),
        delete_template,
        scope="write",
        destructive=True,
    ),
    Tool(
        "create_project_from_template",
        "Create a project from a template key (list_templates): it gets the template's tasks, item fields and "
        "columns, and with upload_id the files the user attached.",
        _obj(
            ["template"],
            template={"type": "string"},
            name={"type": "string"},
            description={"type": "string"},
            org={"type": "string"},
            upload_id=UPLOAD,
            target_fps={"type": "number"},
            up_axis=UP_AXIS,
        ),
        create_project_from_template,
        scope="write",
    ),
]
