"""Agent tools for the data manager and analytics: structured queries, bulk actions,
active time and project analytics."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from visiofirm.actor import current as current_actor
from visiofirm.agent.tools import JSON, PROJECT, Tool, ToolContext, ToolResult, _obj, confirmed
from visiofirm.days import TZ_HELP
from visiofirm.db.repository import ImageFilter, ProjectRepository
from visiofirm.schemas import BulkRequest, TimeReport
from visiofirm.services import analytics as analytics_service
from visiofirm.services import bulk, filters
from visiofirm.services import columns as columns_service

FILTER_TREE = {
    "type": "object",
    "description": "Structured filter tree: {op: and|or|not, rules: [...]}. A rule is "
    "{key: class|attribute|tag|annotator|reviewer|status|stage|confidence|agreement|comments|size|"
    "origin|updated|similarity|col|field|meta|text|split|flagged|objects|predictions|filename, "
    "op: eq|ne|in|not_in|gte|gt|lte|lt|between|contains|has|exists, value: ...}; attribute/field/"
    "meta/col rules name it in name or column, updated between takes [from, to], similarity takes "
    "image or text and min_score.",
}

BULK_ARGS = (
    "action",
    "images",
    "filter",
    "queue",
    "to",
    "kind",
    "split_evenly",
    "stage",
    "min_confidence",
    "origin",
    "classes",
    "split",
    "field",
    "value",
    "mode",
    "reason",
    "format",
    "tasks",
    "split_choices",
    "split_ratios",
    "ref",
    "extract_frames",
    "semantic",
)

DESTRUCTIVE_ACTIONS = frozenset({"delete", "accept_predictions", "discard_predictions"})


def _parse_filter(repo: ProjectRepository, raw: Any) -> ImageFilter:
    if raw is None:
        return ImageFilter()
    return ImageFilter(rules=filters.parse_filter_data(raw))


def query_images(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    image_filter = _parse_filter(repo, args.get("filter"))
    order = str(args.get("order") or "id")
    limit = min(int(args.get("limit", 50)), 500)
    offset = int(args.get("offset", 0))
    columns = args.get("columns")
    keys = [str(c) for c in columns] if columns is not None else None
    rows = repo.image_page(image_filter, order=order, offset=offset, limit=limit)
    total = repo.count_images(image_filter)
    values = columns_service.values_for_images(repo, [row.image_id for row in rows], keys)
    items = []
    for row in rows:
        item_columns = values.get(row.image_id, {})
        items.append(
            {
                "id": row.image_id,
                "image": Path(row.path).name,
                "annotated": row.annotated,
                "predicted": row.predicted,
                "reviewed": row.reviewed,
                "stage": row.stage,
                "split": row.split,
                "objects": row.objects,
                "predictions": row.predictions,
                "max_confidence": row.max_confidence,
                "min_confidence": row.min_confidence,
                "uncertainty": row.uncertainty,
                "agreement": row.agreement,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                "columns": {
                    key: {"num": value.num, "text": value.text} for key, value in item_columns.items()
                },
            }
        )
    return ToolResult(data={"total": total, "items": items})


def project_analytics(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    from_date = None
    to_date = None
    if args.get("from"):
        from datetime import date

        from_date = date.fromisoformat(str(args["from"]))
    if args.get("to"):
        from datetime import date

        to_date = date.fromisoformat(str(args["to"]))
    data = analytics_service.project_analytics(
        repo, from_date=from_date, to_date=to_date, days=int(args.get("days", 30)), tz=args.get("tz")
    )
    if args.get("format") == "csv":
        csv_text = analytics_service.analytics_csv(data)
        return ToolResult(text=csv_text, data={"csv": csv_text})
    return ToolResult(data=data.model_dump(mode="json"))


def bulk_images(ctx: ToolContext, args: JSON) -> ToolResult:
    action = str(args.get("action") or "")
    needs_review = action in ("assign", "accept_predictions", "discard_predictions")
    repo = ctx.project(args, write=True, action="review" if needs_review else None)
    body = BulkRequest.model_validate({key: args[key] for key in BULK_ARGS if key in args})
    if body.action in DESTRUCTIVE_ACTIONS and not confirmed(args):
        targets = bulk.resolve_targets(repo, body, ctx.user.id)
        return ToolResult(
            data={
                "requires_confirmation": True,
                "action": body.action,
                "would_affect": len(targets),
                "message": "Call again with confirm=true to run it.",
            }
        )
    jobs = ctx.require_jobs()
    who = current_actor()
    payload = {
        "project": repo.folder,
        "request": body.model_dump(mode="json", exclude_none=True),
        "user_id": ctx.user.id,
        "channel": who.channel,
        "actor_kind": who.kind,
        "session_id": who.session_id,
    }
    job = jobs.submit(
        "bulk",
        f"bulk:{repo.folder}:{body.action}",
        lambda handle: bulk.run_bulk(repo, body, user_id=ctx.user.id, actor=who, handle=handle),
        payload=payload,
        project=repo.folder,
    )
    return ToolResult(
        data={
            **job.snapshot(),
            "job_id": job.id,
            "hint": "Call wait_job with this id to follow it and read its result.",
        }
    )


def log_time(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True)
    body = TimeReport.model_validate({"seconds": args.get("seconds")})
    recorded = analytics_service.log_time(repo, str(args["image"]), ctx.user.id, body.seconds)
    return ToolResult(data=recorded.model_dump(mode="json"))


ANALYTICS_TOOLS: list[Tool] = [
    Tool(
        "query_images",
        "Query a project's images with a structured filter tree and sort: classes, attributes, tags, "
        "annotators, reviewers, status, stage, confidence, agreement, comments, size, origin, updated "
        "range, similarity, item fields, metadata, custom columns and AND/OR/NOT groups. Sorts by "
        "updated, confidence, agreement, uncertainty, objects, comments or col:<key>.",
        _obj(
            ["project"],
            project=PROJECT,
            filter=FILTER_TREE,
            order={
                "type": "string",
                "description": "id, name, updated, min_confidence, max_confidence, confidence, agreement, "
                "agreement_ai, uncertainty, objects, comments, col:<key>; prefix - descending.",
            },
            columns={"type": "array", "items": {"type": "string"}},
            limit={"type": "integer", "minimum": 1, "maximum": 500},
            offset={"type": "integer", "minimum": 0},
        ),
        query_images,
    ),
    Tool(
        "project_analytics",
        "A project's analytics for a period: per person (images, objects, active time per image, "
        "review and prediction accept/reject rates, agreement and accuracy) and per day (throughput, "
        "active time, accepted/rejected predictions). format=csv returns the tables as CSV.",
        {
            "type": "object",
            "properties": {
                "project": PROJECT,
                "from": {"type": "string", "description": "First day, YYYY-MM-DD."},
                "to": {"type": "string", "description": "Last day, YYYY-MM-DD, inclusive."},
                "days": {"type": "integer", "minimum": 1, "maximum": 3660, "default": 30},
                "tz": {"type": "string", "description": TZ_HELP},
                "format": {"type": "string", "enum": ["json", "csv"], "default": "json"},
            },
            "required": ["project"],
            "additionalProperties": False,
        },
        project_analytics,
    ),
    Tool(
        "bulk_images",
        "Start a background job on selected images or all matching a filter tree: assign, status, "
        "accept_predictions, discard_predictions, split, tag, flag, export or delete. Destructive "
        "actions (delete, accept/discard predictions) return a dry run unless confirm=true.",
        _obj(
            ["project", "action"],
            project=PROJECT,
            action={
                "type": "string",
                "enum": [
                    "assign",
                    "status",
                    "accept_predictions",
                    "discard_predictions",
                    "split",
                    "tag",
                    "flag",
                    "export",
                    "delete",
                ],
            },
            images={"type": "array", "items": {"type": "string"}},
            filter=FILTER_TREE,
            queue={"type": "string", "enum": ["annotate", "review"]},
            to={"type": "array", "items": {"type": "string"}},
            kind={"type": "string", "enum": ["annotate", "review"]},
            split_evenly={"type": "boolean"},
            stage={"type": "string"},
            min_confidence={"type": "number"},
            origin={"type": "string"},
            classes={"type": "array", "items": {"type": "string"}},
            split={"type": "string"},
            field={"type": "string"},
            value={"description": "Tag value (string, or list for a multi field)."},
            mode={"type": "string", "enum": ["set", "add", "remove"]},
            reason={"type": "string"},
            format={"type": "string"},
            tasks={"type": "object"},
            split_choices={"type": "array", "items": {"type": "string"}},
            split_ratios={"type": "object"},
            ref={"type": "string"},
            extract_frames={"type": "boolean"},
            semantic={"type": "boolean"},
            confirm={
                "type": "boolean",
                "description": "Run delete, accept_predictions or discard_predictions.",
            },
        ),
        bulk_images,
        scope="write",
        destructive=True,
    ),
    Tool(
        "log_time",
        "Report active seconds spent on one image visit (idle gaps above a minute are left out).",
        _obj(
            ["project", "image", "seconds"],
            project=PROJECT,
            image={"type": "string", "description": "Image filename within the project."},
            seconds={"type": "number", "minimum": 0.01},
        ),
        log_time,
        scope="write",
    ),
]


__all__ = ["ANALYTICS_TOOLS"]
