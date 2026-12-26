"""Agent tools for a project's tasks: what each asks of its annotators, adding, changing and removing one.

Every other project tool takes an optional ``task`` (see ``ToolContext.project``),
which narrows it to that task's classes and annotations.
"""

from __future__ import annotations

from pydantic import TypeAdapter

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import PROJECT, parameters
from visiofirm.db.tasks import holds_work
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.classes import AskedChange, TaskCreate, TaskUpdate
from visiofirm.services import annotation_tasks, class_policy

_ASKED: TypeAdapter[AskedChange] = TypeAdapter(AskedChange)

KEY = {"type": "string", "description": "The task's key, as list_tasks returns it."}


def list_annotation_types(ctx: ToolContext, args: Arguments) -> ToolResult:
    types = annotation_tasks.annotation_types()
    return ToolResult(data={"annotation_types": [t.model_dump(mode="json") for t in types]})


def list_tasks(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args.only("project"))
    found = annotation_tasks.list_tasks(repo, archived=args.flag("archived"))
    return ToolResult(data={"tasks": [t.model_dump(mode="json") for t in found]})


def request_class_change(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args.only("project"), write=True, annotates=False)
    asked = class_policy.request_change(repo, ctx.user.id, args.read("change", _ASKED))
    return ToolResult(data={**asked.model_dump(mode="json"), "changed": False})


def add_task(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args.only("project"), write=True, action="admin")
    body = TaskCreate.model_validate(args.without("project"))
    return ToolResult(data=annotation_tasks.add_task(repo, body).model_dump(mode="json"))


def update_task(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args.only("project"), write=True, action="admin")
    body = TaskUpdate.model_validate(args.without("project", "key"))
    if body.archived:
        raise ValidationFailed("delete_task with archive=true archives a task", task=args.text("key"))
    if not body.model_fields_set:
        raise ValidationFailed("Give name, config, position or archived to change")
    return ToolResult(data=annotation_tasks.update_task(repo, args.text("key"), body).model_dump(mode="json"))


def delete_task(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args.only("project"), write=True, action="admin")
    key, archive = args.text("key"), args.flag("archive")

    def preview() -> JSON:
        holds = repo.tasks.usage(key)  # without archive, the rehearsal refuses a task that holds work
        outcome = "archive" if holds_work(holds) else "delete"
        return {"task": key, "would": outcome, "holds": holds}

    def act() -> JSON:
        archived = annotation_tasks.remove_task(repo, key, archive=archive)
        return (
            {"deleted_task": key} if archived is None else {"archived_task": archived.model_dump(mode="json")}
        )

    return confirm(args, preview, act, f"delete or archive task {key}")


TOOLS: list[Tool] = [
    Tool(
        "list_annotation_types",
        "What a project's task can be: each annotation type's media, scope (objects or one per image), "
        "geometry, options and export formats.",
        parameters(),
        list_annotation_types,
    ),
    Tool(
        "list_tasks",
        "A project's tasks, in order, each with its annotation type and classes. A preset project has one; "
        "pass a task's key as 'task' to other tools to work on that task only.",
        parameters(
            ["project"],
            project=PROJECT,
            archived={"type": "boolean", "description": "Include archived tasks."},
        ),
        list_tasks,
    ),
    Tool(
        "add_task",
        "Add a task to an image project: boxes, rotated boxes, polygons and image classification can share one. "
        "Its classes are its own.",
        parameters(
            ["project", "key", "type"],
            project=PROJECT,
            key={
                "type": "string",
                "description": "Lower-case letters, digits, - and _; unique in the project.",
            },
            type={"type": "string", "description": "An annotation type's key, from list_annotation_types."},
            name={"type": "string", "description": "Shown in the editor; the type's label when omitted."},
            classes={"type": "array", "items": {"type": "string"}},
            config={
                "type": "object",
                "description": "The type's per-task options; see its config_schema in list_annotation_types.",
            },
        ),
        add_task,
        scope="write",
        unasked=False,
    ),
    Tool(
        "request_class_change",
        "Ask for a change of a locked class list. Only after a tool was refused as the list is locked, with can_ask "
        "true, and only if the person wants it asked: nothing changes until whoever decides approves.",
        parameters(
            ["project", "change"],
            project=PROJECT,
            change={
                "type": "object",
                "description": "One of context.changes as it is, such as {action: add, classes: [truck]} or "
                "{action: rename, from: car, to: van}; also merge, delete, reorder, recolour.",
            },
        ),
        request_class_change,
        scope="write",
        unasked=True,
    ),
    Tool(
        "update_task",
        "Rename a task, change its options, move it among the others, or bring an archived one back.",
        parameters(
            ["project", "key"],
            project=PROJECT,
            key=KEY,
            name={"type": "string"},
            config={
                "type": "object",
                "description": "The type's options, replacing the task's; see list_annotation_types.",
            },
            position={"type": "integer", "minimum": 0, "description": "Its place among the tasks, from 0."},
            archived={"type": "boolean", "description": "false brings an archived task back."},
        ),
        update_task,
        scope="write",
        unasked=False,
    ),
    Tool(
        "delete_task",
        "Delete an empty task with its classes. One that holds annotations is never deleted: with "
        "archive=true it is hidden from the editor and the exports, and its work is kept.",
        parameters(
            ["project", "key"],
            project=PROJECT,
            key=KEY,
            archive={"type": "boolean", "description": "Archive the task if it holds annotations."},
        ),
        delete_task,
        scope="write",
        destructive=True,
    ),
]
