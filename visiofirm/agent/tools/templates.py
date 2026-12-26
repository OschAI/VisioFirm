"""Tools for project templates."""

from __future__ import annotations

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import PROJECT, UP_AXIS, UPLOAD, parameters
from visiofirm.schemas.labels import (
    TemplateCreate,
)
from visiofirm.services import templates as templates_service


def list_templates(ctx: ToolContext, args: Arguments) -> ToolResult:
    if args.maybe_text("key"):
        found = templates_service.get_template(args.text("key"), user_id=ctx.user.id)
        return ToolResult(data={"template": found.model_dump(mode="json", exclude_none=True)})
    listed = templates_service.list_templates(ctx.user.id)
    return ToolResult(
        data={"templates": [template.model_dump(mode="json", exclude_none=True) for template in listed]}
    )


def save_template(ctx: ToolContext, args: Arguments) -> ToolResult:
    source = ctx.project(args, write=True, annotates=False) if args.maybe_text("project") else None
    body = TemplateCreate.model_validate(
        {key: value for key, value in args.items() if key != "project" or value is not None}
    )
    made = templates_service.create_template(body, user_id=ctx.user.id, source_repo=source)
    return ToolResult(data=made.model_dump(mode="json", exclude_none=True))


def delete_template(ctx: ToolContext, args: Arguments) -> ToolResult:
    key = args.text("key")

    def preview() -> JSON:
        found = templates_service.get_template(key, user_id=ctx.user.id)
        return {"would_delete": {"key": found.key, "name": found.name}}

    def act() -> JSON:
        templates_service.delete_template(key, user_id=ctx.user.id)
        return {"deleted_template": key}

    return confirm(args, preview, act, "delete a template")


def create_project_from_template(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.projects import ProjectCreate
    from visiofirm.services.project_creation import create_project as create

    body = ProjectCreate.model_validate({"classes": [], **args})
    detail = create(body, ctx.user, ctx.require_jobs())
    return ToolResult(data=detail.model_dump(mode="json"))


TOOLS: list[Tool] = [
    Tool(
        "list_templates",
        "List the built-in project.json templates (Driving scenes, Retail shelf audit, Medical study, Street "
        "multimodal, Count events in a video) and saved custom templates; pass key for one template.",
        parameters(key={"type": "string"}),
        list_templates,
    ),
    Tool(
        "save_template",
        "Save a template from a project's schema (project=) or a project.json document.",
        parameters(
            ["name"],
            name={"type": "string"},
            description={"type": "string"},
            project=PROJECT,
            key={"type": "string"},
            document={"type": "object"},
        ),
        save_template,
        scope="write",
        unasked=True,
    ),
    Tool(
        "delete_template",
        "Delete a saved custom template (built-in templates cannot be deleted).",
        parameters(["key"], key={"type": "string"}),
        delete_template,
        scope="write",
        destructive=True,
    ),
    Tool(
        "create_project_from_template",
        "Create a project from a template key (list_templates): it gets the template's tasks, item fields and "
        "columns, and with upload_id the files the user attached.",
        parameters(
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
        unasked=True,
    ),
]
