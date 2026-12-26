"""Tools for comments and issues on images."""

from __future__ import annotations

from typing import get_args

from pydantic import TypeAdapter

from visiofirm.agent.tools.answers import image_id_of
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import IMAGE, PROJECT, parameters
from visiofirm.schemas.comments import IssueCategory

_CATEGORY = TypeAdapter[IssueCategory](IssueCategory)


def list_comments(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import comments

    repo = ctx.project(args)
    if args.maybe_text("image"):
        found = comments.list_for_image(image_id_of(repo, args.text("image")), ctx.user.id)
    else:
        found = comments.list_for_project(
            repo,
            ctx.user.id,
            unresolved=args.flag("unresolved"),
            mentioning_me=args.flag("mentions_me"),
            kind="issue" if args.flag("issues") else None,
        )
    keep = {
        "id",
        "kind",
        "category",
        "image",
        "parent_id",
        "author",
        "body",
        "mentions",
        "resolved",
        "created_at",
    }
    return ToolResult(data={"comments": [c.model_dump(include=keep) for c in found]})


def add_comment(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.comments import CommentCreate
    from visiofirm.services import comments

    repo = ctx.project(args)
    made = comments.create(
        repo,
        image_id_of(repo, args.text("image")),
        ctx.user.id,
        CommentCreate(
            body=args.text("body"),
            parent_id=args.maybe_integer("parent_id"),
            kind="issue" if args.maybe_text("issue") else "comment",
            category=args.maybe("issue", _CATEGORY),
            x=args.maybe_number("x"),
            y=args.maybe_number("y"),
        ),
    )
    return ToolResult(data={"comment_id": made.id, "mentions": made.mentions})


TOOLS: list[Tool] = [
    Tool(
        "list_comments",
        "Comments on one image, or across the project: only unresolved ones, only those that "
        "@mention you, or only the issues.",
        parameters(
            ["project"],
            project=PROJECT,
            image=IMAGE,
            unresolved={"type": "boolean"},
            mentions_me={"type": "boolean"},
            issues={"type": "boolean"},
        ),
        list_comments,
    ),
    Tool(
        "add_comment",
        "Comment on an image, or reply in a thread with parent_id; @username asks a member. issue: "
        "file it as an issue under that category; x and y pin it to a point, in pixels.",
        parameters(
            ["project", "image", "body"],
            project=PROJECT,
            image=IMAGE,
            body={"type": "string"},
            parent_id={"type": "integer"},
            issue={"type": "string", "enum": list(get_args(IssueCategory))},
            x={"type": "number"},
            y={"type": "number"},
        ),
        add_comment,
        scope="write",
        unasked=True,
    ),
]
