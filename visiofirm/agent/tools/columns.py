"""Tools for custom columns, and for querying items by them."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from operator import itemgetter
from pathlib import Path
from typing import get_args

from pydantic import JsonValue, TypeAdapter

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.images import SimpleFilters, column_values, simple_filter
from visiofirm.agent.tools.parameters import PROJECT, parameters
from visiofirm.db.columns.definitions import list_columns
from visiofirm.db.columns.stored import stored_values
from visiofirm.db.filters.tree import Rule
from visiofirm.db.records import ImageFilter
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import VideoRecord
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schema.document import ColumnFormat
from visiofirm.schemas.images import ColumnValueOut
from visiofirm.schemas.labels import (
    ColumnCreate,
    ColumnUpdate,
)
from visiofirm.services import columns as columns_service
from visiofirm.services.column_filters import column_filter_of
from visiofirm.services.filter_rules import column_rules

_WHERE = TypeAdapter[dict[str, JsonValue]](dict[str, JsonValue])


def add_column(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    raw = args.get("column")
    if raw is None:
        raw = args.without("project", "confirm", "strategy", "note")
    body = ColumnCreate.model_validate(raw)
    created = columns_service.create_column(repo, body, user_id=ctx.user.id)
    job_id = columns_service.schedule_recompute(ctx.jobs, repo, [created.key])
    return ToolResult(data={"column": created.model_dump(mode="json"), "recompute_job_id": job_id})


def update_column(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    key = args.text("key")
    body = ColumnUpdate.model_validate(args.without("project", "key"))
    if not body.model_fields_set:
        raise ValidationFailed("Give something to change on the column", column=key)
    updated, redefined = columns_service.update_column(repo, key, body, user_id=ctx.user.id)
    job_id = columns_service.schedule_recompute(ctx.jobs, repo, [key] if redefined else [])
    return ToolResult(data={"column": updated.model_dump(mode="json"), "recompute_job_id": job_id})


def delete_column(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    key = args.text("key")
    found = next((c for c in list_columns(repo.project_scope) if c.key == key), None)
    if found is None:
        raise NotFound("No such column", column=key)

    def act() -> JSON:
        columns_service.delete_column(repo, key, user_id=ctx.user.id)
        return {"deleted_column": key}

    return confirm(args, lambda: {"would_delete": found.model_dump(mode="json")}, act, f"delete column {key}")


def query_items(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    where = args.maybe("where", _WHERE) or {}
    asked = [column_filter_of(key, value) for key, value in where.items() if key.startswith("col.")]
    plain = {key: value for key, value in where.items() if key in SimpleFilters.__annotations__}
    page = _Page(
        order=args.maybe_text("order") or "id",
        columns=args.maybe_texts("columns"),
        offset=args.integer("offset", 0),
        limit=min(args.integer("limit", 50), 500),
    )
    if repo.setup_type.media != "video":
        found = replace(simple_filter(plain), columns=column_rules(repo, asked))
        return ToolResult(data=_images(repo, found, page))
    if plain:
        raise ValidationFailed(
            "Video item queries support custom-column filters only (col.<key>)", filters=sorted(plain)
        )
    return ToolResult(data=_videos(repo, column_rules(repo, asked, "video"), page))


@dataclass(frozen=True, slots=True)
class _Page:
    order: str
    columns: list[str] | None  # None: every one
    offset: int
    limit: int

    @property
    def sort_column(self) -> str | None:
        by_column = self.order.startswith(("col:", "-col:", "col:-"))
        return self.order.split(":", 1)[1].lstrip("-") if by_column else None

    @property
    def descending(self) -> bool:
        return self.order.startswith(("-", "col:-"))


def _images(repo: ProjectRepository, wanted: ImageFilter, page: _Page) -> JSON:
    rows = repo.browser.page(wanted, order=page.order, offset=page.offset, limit=page.limit)
    values = stored_values(repo.project_scope, "image", [row.image_id for row in rows], page.columns)
    items = [
        {
            "id": row.image_id,
            "image": Path(row.path).name,
            "annotated": row.annotated,
            "predicted": row.predicted,
            "reviewed": row.reviewed,
            "columns": column_values(values.get(row.image_id, {})),
        }
        for row in rows
    ]
    return {"total": repo.browser.count(wanted), "items": items}


def _videos(repo: ProjectRepository, rules: tuple[Rule, ...], page: _Page) -> JSON:
    rows = repo.videos.matching(rules)
    # Every column, as the sort may read one that is not returned.
    values = stored_values(repo.project_scope, "video", [row.video_id for row in rows])
    if page.sort_column is not None:
        if page.sort_column not in {column.key for column in list_columns(repo.project_scope)}:
            raise ValidationFailed("Unknown column", column=page.sort_column)
        rows = _sorted(rows, values, page.sort_column, descending=page.descending)
    items = [
        {
            "id": row.video_id,
            "video": row.name,
            "duration": row.duration,
            "fps": row.fps,
            "frame_count": row.frame_count,
            "columns": column_values(values.get(row.video_id, {}), page.columns),
        }
        for row in rows[page.offset : page.offset + page.limit]
    ]
    return {"total": len(rows), "items": items}


def _sorted(
    rows: Sequence[VideoRecord],
    values: dict[int, dict[str, ColumnValueOut]],
    column: str,
    *,
    descending: bool,
) -> list[VideoRecord]:
    """By one column's value; the videos without one come last either way."""
    present: list[tuple[tuple[float, str, int], VideoRecord]] = []
    absent = []
    for row in rows:
        value = values.get(row.video_id, {}).get(column)
        if value is None or (value.num is None and value.text is None):
            absent.append(row)
        else:
            present.append(
                ((value.num or 0.0, "" if value.num is not None else value.text or "", row.video_id), row)
            )
    present.sort(key=itemgetter(0), reverse=descending)
    return [row for _, row in present] + absent


TOOLS: list[Tool] = [
    Tool(
        "add_column",
        "Add a custom grid column (at most 10 per project). Sources: item field, metadata key, count per task "
        "and class, task/field agreement, aggregate over objects or events, suggestion stat. Its values are "
        "computed for existing items by a background job.",
        parameters(
            ["project", "column"],
            project=PROJECT,
            column={
                "type": "object",
                "description": "A column definition: {name, source: {type: field|meta|count|agreement|aggregate|prediction, ...}, key?, format?, show_in_editor?}.",
            },
        ),
        add_column,
        scope="write",
        unasked=False,
    ),
    Tool(
        "update_column",
        "Change a custom column: its name, source, format, place or where it shows. A new source or format "
        "recomputes its values in the background.",
        parameters(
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
        unasked=False,
    ),
    Tool(
        "delete_column",
        "Delete a custom column and its values; what they were computed from stays.",
        parameters(["project", "key"], project=PROJECT, key={"type": "string"}),
        delete_column,
        scope="write",
        destructive=True,
    ),
    Tool(
        "query_items",
        "Query the project's items with custom column filters and sorting: where={'col.pedestrians__gte': 2}, "
        "order='-col:vehicles', columns=['pedestrians', 'cases_placed'].",
        parameters(
            ["project"],
            project=PROJECT,
            where={
                "type": "object",
                "description": "Filters: col.<key>[__op]: value, or a list with eq, ne and in; or image filters.",
            },
            order={"type": "string", "description": "id, name, or col:<key> / -col:<key>."},
            columns={"type": "array", "items": {"type": "string"}},
            limit={"type": "integer", "minimum": 1, "maximum": 500},
            offset={"type": "integer", "minimum": 0},
        ),
        query_items,
    ),
]
