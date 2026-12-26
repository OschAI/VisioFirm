"""Tools that ask a person to look, and close the question again."""

from __future__ import annotations

from pathlib import Path

from visiofirm.agent.tools.answers import image_id_of
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import IMAGE, PROJECT, parameters


def flag_for_review(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import flagging

    repo = ctx.project(args, write=True)
    row = flagging.flag(
        repo, image_id_of(repo, args.text("image")), args.text("reason"), args.maybe_integer("annotation_id")
    )
    return ToolResult(data={"flag_id": row["id"], "image": args.text("image")})


def list_flags(ctx: ToolContext, args: Arguments) -> ToolResult:

    repo = ctx.project(args)
    rows = repo.flags.all(
        open_only=not args.flag("include_resolved"),
        image_id=image_id_of(repo, args.text("image")) if args.maybe_text("image") else None,
    )
    names = {r.image_id: Path(r.path).name for r in repo.images.all()}
    return ToolResult(
        data={
            "flags": [
                {
                    "id": r["id"],
                    "image": names.get(int(str(r["image_id"]))),
                    "reason": r["reason"],
                    "annotation_id": r["annotation_id"],
                    "origin": r["origin"],
                    "resolved": r["resolved_at"] is not None,
                }
                for r in rows
            ]
        }
    )


def resolve_flag(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import flagging

    repo = ctx.project(args, write=True)
    row = flagging.resolve_flag(repo, args.integer("flag_id"), (args.maybe_text("resolution") or ""))
    return ToolResult(data={"flag_id": row["id"], "resolved": True})


TOOLS: list[Tool] = [
    Tool(
        "flag_for_review",
        "Ask a person to look at an image or one annotation, with a reason. Use this "
        "instead of guessing when unsure.",
        parameters(
            ["project", "image", "reason"],
            project=PROJECT,
            image=IMAGE,
            reason={"type": "string"},
            annotation_id={"type": "integer"},
        ),
        flag_for_review,
        scope="write",
        unasked=True,
    ),
    Tool(
        "list_flags",
        "Open review flags in a project.",
        parameters(["project"], project=PROJECT, image=IMAGE, include_resolved={"type": "boolean"}),
        list_flags,
    ),
    Tool(
        "resolve_flag",
        "Close a review flag once its question is answered.",
        parameters(
            ["project", "flag_id"],
            project=PROJECT,
            flag_id={"type": "integer"},
            resolution={"type": "string"},
        ),
        resolve_flag,
        scope="write",
        unasked=False,
    ),
]
