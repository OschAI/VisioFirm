"""Tools for an item's answers and its metadata."""

from __future__ import annotations

from collections.abc import Mapping

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import PROJECT, parameters
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.labels import (
    ItemMetaPatch,
    ItemResponseSave,
    ItemsMetaIn,
)
from visiofirm.services.responses import answers, metadata, storing

ITEM_ID = {
    "type": "integer",
    "minimum": 1,
    "description": "Item id: image id, or video id on a video project.",
}
SET = {"type": "integer", "minimum": 0, "description": "0 for the final answer; an annotation set id."}


def get_response(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    found = answers.get_response(
        repo, args.integer("item_id"), set_id=args.integer("set", 0), user_id=ctx.user.id
    )
    return ToolResult(data=found.model_dump(mode="json", exclude_none=True))


def write_response(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=not args.flag("validate_only"))
    payload = args.only("values", "events", "segments", "schema_version", "origin", "confidence", "run_id")
    body = ItemResponseSave.model_validate(payload)
    set_id = args.integer("set", 0)
    if args.flag("validate_only"):
        validation = answers.validate_response(
            repo, args.integer("item_id"), body, set_id=set_id, user_id=ctx.user.id
        )
        return ToolResult(data=validation.model_dump(mode="json"))
    found = storing.save_response(
        repo,
        args.integer("item_id"),
        body,
        set_id=set_id,
        if_match=args.maybe_text("if_match"),
        draft=args.flag("draft"),
        user_id=ctx.user.id,
    )
    return ToolResult(data=found.model_dump(mode="json", exclude_none=True))


def set_meta(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    if args.get("items"):
        entries = args["items"]
        if isinstance(entries, Mapping):
            entries = [{"filename": name, "meta": meta} for name, meta in entries.items()]
        body = ItemsMetaIn.model_validate({"items": entries, "merge": args.flag("merge", True)})
        applied = metadata.bulk_meta(repo, body)
        return ToolResult(data=applied.model_dump(mode="json"))
    if args.get("item_id") is None:
        raise ValidationFailed("Give item_id and meta, or items")
    if args.flag("replace") and args.get("meta") is None:
        raise ValidationFailed("Give the meta that replaces the item's; {} clears it")
    patch = ItemMetaPatch.model_validate({"meta": args.get("meta") or {}, "replace": args.flag("replace")})
    out = metadata.patch_meta(repo, args.integer("item_id"), patch)
    return ToolResult(data=out.model_dump(mode="json", exclude_none=True))


TOOLS: list[Tool] = [
    Tool(
        "get_response",
        "One item's answers: item field values and, on video, timeline events and segments.",
        parameters(["project", "item_id"], project=PROJECT, item_id=ITEM_ID, set=SET),
        get_response,
    ),
    Tool(
        "write_response",
        "Write an item's answers (fields, and on video events/segments); validated against the schema and "
        "ETag-checked. With validate_only=true, only validate and return blocking/warning issues.",
        parameters(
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
        unasked=False,
        only_looks="validate_only",
    ),
    Tool(
        "set_meta",
        "Set read-only item metadata (device, site, shift...): one item with item_id and meta, or many by "
        "filename with items={filename: {...}}. Null removes a key; merge=false replaces.",
        parameters(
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
        unasked=False,
    ),
]
