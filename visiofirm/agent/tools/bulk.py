"""The tool that does one thing to many images, as a background job."""

from __future__ import annotations

from pydantic import JsonValue

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirmed
from visiofirm.agent.tools.images import FILTER_TREE
from visiofirm.agent.tools.parameters import PROJECT, parameters
from visiofirm.core.actor import current as current_actor
from visiofirm.schemas.bulk import BulkRequest
from visiofirm.services import bulk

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
    "unannotated",
    "extract_frames",
    "semantic",
)
DESTRUCTIVE_ACTIONS = frozenset({"delete", "accept_predictions", "discard_predictions"})


def bulk_images(ctx: ToolContext, args: Arguments) -> ToolResult:
    body = BulkRequest.model_validate(args.only(*BULK_ARGS))
    repo = ctx.project(args, write=True)
    right = bulk.require_rights(repo, body, ctx.user.id)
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
    payload: dict[str, JsonValue] = {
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
        right=right,
    )
    return ToolResult(
        data={
            **job.snapshot(),
            "job_id": job.id,
            "hint": "Call wait_job with this id to follow it and read its result.",
        }
    )


TOOLS: list[Tool] = [
    Tool(
        "bulk_images",
        "Start a background job on selected images or all matching a filter tree: assign, status, "
        "accept_predictions, discard_predictions, split, tag, flag, export or delete. Destructive "
        "actions (delete, accept/reject suggestions) return a dry run unless confirm=true.",
        parameters(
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
            min_confidence={
                "type": "number",
                "description": "accept_predictions: only suggestions this sure, 0.5 when left out. "
                "discard_predictions: only those this sure, every one when left out.",
            },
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
            unannotated={"type": "boolean", "description": "export: also the images that nobody annotated."},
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
]
