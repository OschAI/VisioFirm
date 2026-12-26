"""Team workflow tools: assigning work, taking the next task, claims, skips and review decisions.

An agent works a queue the way a person does: ``next_task`` claims an image,
it writes suggestions or asks for review, and ``skip_image`` leaves what it
cannot do. Assigning and reviewing need the review permission, as they do
for a person.
"""

from __future__ import annotations

from typing import get_args

from pydantic import TypeAdapter

from visiofirm.agent.tools.answers import image_id_of
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import IMAGE, PROJECT, parameters
from visiofirm.domain import QueueKind
from visiofirm.schemas.comments import IssueCategory
from visiofirm.schemas.workflow import AssignmentCreate, ImageTask, ReviewDecision, SkipRequest
from visiofirm.services import workflow

_KIND = TypeAdapter[QueueKind](QueueKind)

KIND = {"type": "string", "enum": list(get_args(QueueKind)), "description": "annotate (default), or review."}
TASK_FIELDS = {"image", "stage", "submitted_by", "can_review"}


def _task(task: ImageTask) -> JSON:
    return {
        **task.model_dump(include=TASK_FIELDS),
        "assignees": [h.name for h in task.assignees],
        "editing": [h.name for h in task.claims],
    }


def assign_images(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True, action="review")
    request = AssignmentCreate.model_validate(args.only("images", "to", "kind", "split"))
    return ToolResult(data=workflow.assign(repo, ctx.user.id, request).model_dump())


def next_task(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    kind = args.maybe("kind", _KIND) or "annotate"
    if args.flag("peek"):
        return ToolResult(data={"image": None, "queue": workflow.queue(repo, ctx.user.id, kind).model_dump()})
    found = workflow.next_task(
        repo,
        ctx.user.id,
        kind,
        order=args.maybe_text("order") or "default",
        threshold=args.number("threshold", 0.5),
        task=args.maybe_text("task"),
        run_id=args.maybe_text("run_id"),
    )
    return ToolResult(
        data={"image": _task(found.image) if found.image else None, "queue": found.queue.model_dump()}
    )


def claim_image(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    image_id = image_id_of(repo, args.text("image"))
    if args.flag("release"):
        workflow.release(repo, image_id, ctx.user.id)
        return ToolResult(data={"image": args.text("image"), "released": True})
    return ToolResult(data=_task(workflow.claim(repo, image_id, ctx.user.id)))


def skip_image(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    request = SkipRequest(
        reason=(args.maybe_text("reason") or ""), kind=args.maybe("kind", _KIND) or "annotate"
    )
    return ToolResult(
        data=_task(workflow.skip(repo, image_id_of(repo, args.text("image")), ctx.user.id, request))
    )


def review_image(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True, action="review")
    decision = ReviewDecision.model_validate(args.only("decision", "comment", "category", "assignee"))
    return ToolResult(
        data=_task(workflow.review(repo, image_id_of(repo, args.text("image")), ctx.user.id, decision))
    )


TOOLS: list[Tool] = [
    Tool(
        "assign_images",
        "Give images to people (usernames) to annotate or review, replacing their open tasks; an empty "
        "'to' returns them to the pool. split shares them evenly. Needs the review permission.",
        parameters(
            ["project", "images"],
            project=PROJECT,
            images={"type": "array", "items": {"type": "string"}, "description": "Filenames."},
            to={"type": "array", "items": {"type": "string"}, "description": "Usernames."},
            kind=KIND,
            split={"type": "boolean"},
        ),
        assign_images,
        scope="write",
        unasked=False,
    ),
    Tool(
        "next_task",
        "Claim the next image of your queue (assigned to you first, then rework, then the pool) and "
        "say how many remain. peek: only the counts, nothing claimed. image is null when the queue is "
        "empty or you reached the project's task limit. order picks the next image by uncertainty: "
        "least_confident, margin or no_predictions_above threshold.",
        parameters(
            ["project"],
            project=PROJECT,
            kind=KIND,
            peek={"type": "boolean"},
            order={
                "type": "string",
                "enum": ["default", "least_confident", "margin", "no_predictions_above"],
                "description": "Label next by uncertainty instead of image order.",
            },
            threshold={"type": "number", "default": 0.5, "minimum": 0, "maximum": 1},
            task={"type": "string", "description": "Task whose suggestions rank uncertainty."},
            run_id={"type": "string", "description": "Only this model run's suggestions."},
        ),
        next_task,
        scope="write",
        unasked=True,
    ),
    Tool(
        "claim_image",
        "Say you are working on an image, so others see it and the queue does not hand it out; a claim "
        "lapses after ten minutes and never blocks a save. release: you are done with it.",
        parameters(["project", "image"], project=PROJECT, image=IMAGE, release={"type": "boolean"}),
        claim_image,
        scope="write",
        unasked=True,
    ),
    Tool(
        "skip_image",
        "Leave an image of your queue for now, with a reason (posted as a comment; some projects "
        "require one). The project decides whether it comes back to you.",
        parameters(["project", "image"], project=PROJECT, image=IMAGE, reason={"type": "string"}, kind=KIND),
        skip_image,
        scope="write",
        unasked=True,
    ),
    Tool(
        "review_image",
        "Accept a submitted image, or reject it with a comment, which becomes an issue on the image; "
        "the rework goes where the project says, or to assignee. Not your own work. Needs the review "
        "permission.",
        parameters(
            ["project", "image", "decision"],
            project=PROJECT,
            image=IMAGE,
            decision={"type": "string", "enum": ["accept", "reject"]},
            comment={"type": "string"},
            category={"type": "string", "enum": list(get_args(IssueCategory))},
            assignee={"type": "string", "description": "Username to give the rework to."},
        ),
        review_image,
        scope="write",
        unasked=False,
    ),
]
