"""Tools for projects as a whole: finding, making, filling, describing, handing over and deleting them."""

from __future__ import annotations

from collections.abc import Callable

from pydantic import TypeAdapter

from visiofirm.accounts.access import project_root
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import PROJECT, UP_AXIS, UPLOAD, parameters
from visiofirm.domain import SetupType, UpAxis
from visiofirm.errors import VisioFirmError
from visiofirm.schemas.projects import Visibility

_VISIBILITY = TypeAdapter[Visibility](Visibility)
_UP_AXIS = TypeAdapter[UpAxis](UpAxis)

ANNOTATION_STYLE = {
    "type": "object",
    "description": "The project's annotation layout. defaults: {render_mode: outline|fill|outline_fill, "
    "stroke_width, fill_opacity}; selected: {stroke_color, stroke_width}; preannotation: {fill_opacity}; "
    "classes: {<class>: {stroke_color '#rrggbb', fill_color, stroke_width, fill_opacity, render_mode}}. "
    "Each of the four is replaced as a whole; one left out stays.",
}


def list_projects(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.db.organisations import get_organisation_store
    from visiofirm.db.repository import ProjectRepository

    out = []
    for record in get_organisation_store().projects_visible_to(ctx.user.id):
        try:
            repo = ProjectRepository.open(project_root(record.name))
            info, totals = repo.project.info(), repo.statistics.totals()
        except VisioFirmError:
            continue
        out.append(
            {
                "project": record.name,
                "name": info.name,
                "type": str(info.setup_type),
                "classes": repo.classes.names(),
                "images": totals.images,
                "annotated": totals.annotated,
                "reviewed": totals.reviewed,
                "archived": record.archived,
            }
        )
    return ToolResult(data={"projects": out})


def get_project(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.versions.refs import count_refs, head

    repo = ctx.project(args)
    info, stats = repo.project.info(), repo.statistics.summary()
    predicted = sum(1 for s in repo.browser.statuses() if s.predicted)
    return ToolResult(
        data={
            "project": repo.folder,
            "name": info.name,
            "type": str(info.setup_type),
            "description": info.description,
            "classes": repo.classes.names(),
            "labeling_guide": repo.project.guide(),
            "images": stats.total_images,
            "annotated_images": stats.annotated_images,
            "images_with_predictions": predicted,
            "reviewed_images": stats.reviewed_images,
            "class_distribution": stats.class_distribution,
            "versions": {"head": head(repo), **count_refs(repo)},
        }
    )


def set_labeling_guide(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import guide

    repo = ctx.project(args, write=True, action="admin")
    saved = guide.write(repo, ctx.user.id, args.text("guide"))
    return ToolResult(data={"saved": True, "length": len(saved.guide), "version": saved.version})


def get_project_settings(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import project_settings

    return ToolResult(data=project_settings.read(ctx.project(args), ctx.user.id).model_dump(mode="json"))


def update_project_settings(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.projects import ProjectSettingsUpdate
    from visiofirm.services import project_settings

    repo = ctx.project(args, write=True, action="settings", annotates=False)
    changes = ProjectSettingsUpdate.model_validate(args.without("project"))
    project_settings.update(repo, ctx.user.id, changes)
    return ToolResult(data=project_settings.read(repo, ctx.user.id).model_dump(mode="json"))


def _lifecycle(
    ctx: ToolContext,
    args: Arguments,
    what: str,
    preview: JSON,
    act: Callable[[str], JSON],
    *,
    rehearsed: bool = True,
) -> ToolResult:
    """A dry run of a lifecycle change, or the change itself once confirmed (owners only)."""
    from visiofirm.services import project_settings

    repo = ctx.project(args)
    project_settings.require_owner(repo.folder, ctx.user.id)
    current = project_settings.read(repo, ctx.user.id)
    summary = {"project": current.project, "org": current.org, "visibility": current.visibility}
    return confirm(
        args,
        lambda: {**summary, "archived": current.archived, **preview},
        lambda: act(current.project),
        what,
        rehearsed=rehearsed,
    )


def archive_project(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import project_settings

    archived = args.flag("archived", True)

    def act(folder: str) -> JSON:
        project_settings.set_archived(folder, ctx.user.id, archived)
        return {"project": folder, "archived": archived}

    return _lifecycle(ctx, args, "archive" if archived else "unarchive", {"would_archive": archived}, act)


def set_project_visibility(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import project_settings

    visibility = args.read("visibility", _VISIBILITY)

    def act(folder: str) -> JSON:
        project_settings.set_visibility(folder, ctx.user.id, visibility)
        return {"project": folder, "visibility": visibility}

    return _lifecycle(ctx, args, f"make it {visibility}", {"would_be": visibility}, act)


def transfer_project(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.projects import ProjectTransfer
    from visiofirm.services import project_settings

    target = ProjectTransfer(org=args.maybe_text("org"), user=args.maybe_text("user"))

    def act(folder: str) -> JSON:
        org = project_settings.transfer(folder, ctx.user.id, target)
        return {"project": folder, "org": org.slug}

    return _lifecycle(ctx, args, "transfer", {"would_go_to": target.model_dump(exclude_none=True)}, act)


def delete_project(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import project_settings

    stats = ctx.project(args).statistics.summary()

    def act(folder: str) -> JSON:
        project_settings.delete(folder, ctx.user.id)
        return {"project": folder, "deleted": True}

    preview = {
        "would_delete_images": stats.total_images,
        "annotated_images": stats.annotated_images,
        "by_class": stats.class_distribution,
    }
    # Not rehearsed: it removes the folder at once.
    return _lifecycle(ctx, args, "delete the project", preview, act, rehearsed=False)


def create_project(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.projects import ProjectCreate
    from visiofirm.services.project_creation import create_project as create

    body = ProjectCreate.model_validate(args)
    detail = create(body, ctx.user, ctx.require_jobs())
    return ToolResult(data=detail.model_dump(mode="json"))


def import_upload(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.imports.upload import ingest

    repo = ctx.project(args, write=True, action="media")
    result = ingest(
        repo,
        args.text("upload_id"),
        ctx.user.id,
        args.number("target_fps", 5.0),
        up_axis=(args.maybe("up_axis", _UP_AXIS) or "auto"),
        jobs=ctx.jobs,
    )
    return ToolResult(data=result.model_dump(mode="json"))


def create_sample_project(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.projects import SampleProjectCreate
    from visiofirm.services.sample_project import create_sample_project as create

    body = SampleProjectCreate.model_validate(args)
    found = create(body, ctx.user, ctx.require_jobs())
    return ToolResult(data=found.model_dump())


TOOLS: list[Tool] = [
    Tool(
        "list_projects",
        "Projects you can open, with type, classes and progress.",
        parameters(),
        list_projects,
    ),
    Tool(
        "get_project",
        "One project: type, classes, labelling guide, progress, class distribution, versions. "
        "Read this (especially the labelling guide) before labelling.",
        parameters(["project"], project=PROJECT),
        get_project,
    ),
    Tool(
        "set_labeling_guide",
        "Replace the project's labelling guide (class definitions, edge cases).",
        parameters(["project", "guide"], project=PROJECT, guide={"type": "string"}),
        set_labeling_guide,
        scope="write",
        unasked=False,
    ),
    Tool(
        "get_project_settings",
        "A project's settings: display name, description, guide, classes, annotation layout, "
        "pre-annotation defaults, workspace, visibility and whether it is archived.",
        parameters(["project"], project=PROJECT),
        get_project_settings,
    ),
    Tool(
        "update_project_settings",
        "Change some of a project's settings; what is left out stays.",
        parameters(
            ["project"],
            project=PROJECT,
            name={"type": "string", "description": "Display name; the folder (URL) never changes."},
            description={"type": "string"},
            labeling_guide={"type": "string"},
            annotation_style=ANNOTATION_STYLE,
            preannotation={
                "type": "object",
                "properties": {
                    "box_threshold": {"type": "number", "minimum": 0.05, "maximum": 0.95},
                    "review_threshold": {"type": "number", "minimum": 0, "maximum": 1},
                },
                "additionalProperties": False,
            },
            annotators={
                "type": "object",
                "description": "{blind}: whether annotators see others' sets before submitting their own.",
            },
            workflow={
                "type": "object",
                "description": "How work is handed out and reviewed: {overlap, review: off|all|sample, "
                "review_sample, self_review, skip, skip_comment, reject, task_limit}; get_project_settings "
                "has the current one, and what is left out stays.",
            },
        ),
        update_project_settings,
        scope="write",
        unasked=False,
    ),
    Tool(
        "archive_project",
        "Archive a project (read-only, hidden from the dashboard) or, with archived=false, unarchive it. "
        "Owners only.",
        parameters(["project"], project=PROJECT, archived={"type": "boolean", "default": True}),
        archive_project,
        scope="write",
        destructive=True,
    ),
    Tool(
        "set_project_visibility",
        "Who sees a project in its workspace: 'organisation' (every member) or 'private' "
        "(its creator and the workspace's owners). Owners only.",
        parameters(
            ["project", "visibility"],
            project=PROJECT,
            visibility={"type": "string", "enum": ["organisation", "private"]},
        ),
        set_project_visibility,
        scope="write",
        destructive=True,
    ),
    Tool(
        "transfer_project",
        "Hand a project to a workspace you own (org: its slug) or to a person's personal "
        "workspace (user: username or email). Give exactly one. Owners only.",
        parameters(["project"], project=PROJECT, org={"type": "string"}, user={"type": "string"}),
        transfer_project,
        scope="write",
        destructive=True,
    ),
    Tool(
        "delete_project",
        "Delete a project with its images, annotations and versions, for good. Owners only.",
        parameters(["project"], project=PROJECT),
        delete_project,
        scope="write",
        destructive=True,
    ),
    Tool(
        "create_project",
        "Create a project. With upload_id (from files the user attached in the chat) its images, videos, "
        "zip archives and COCO/YOLO annotation files are imported. Video setup types take videos; 3D Scene "
        "takes point clouds and meshes (PLY, PCD, LAS/LAZ, OBJ, GLB, glTF, STL), converted in the background.",
        parameters(
            ["setup_type"],
            name={"type": "string", "description": "Project name; one is made up when omitted."},
            setup_type={
                "type": "string",
                "enum": [str(t) for t in SetupType],
                "description": "A preset, with classes; or Multi-task, with tasks.",
            },
            classes={"type": "array", "items": {"type": "string"}, "minItems": 1},
            attributes={
                "type": "object",
                "description": "With classes: attributes by class, {class: [{key, type, options}]}; "
                "inspect_upload gives those of the files.",
            },
            tasks={
                "type": "array",
                "description": "Multi-task only: [{key, type, name, classes}], type from list_annotation_types.",
                "items": {"type": "object"},
            },
            description={"type": "string"},
            upload_id=UPLOAD,
            target_fps={"type": "number", "default": 5, "description": "Video: frames sampled per second."},
            up_axis=UP_AXIS,
            org={"type": "string", "description": "Workspace slug; your personal workspace by default."},
            ocr_language={
                "type": "string",
                "description": "OCR projects: the default language of their text, BCP-47 (en, fr, ja).",
            },
        ),
        create_project,
        scope="write",
        unasked=True,
    ),
    Tool(
        "import_upload",
        "Add the files of an upload (attached in the chat) to an existing project: images or videos, "
        "archives, and annotation files, which are attached to their images.",
        parameters(
            ["project", "upload_id"],
            project=PROJECT,
            upload_id=UPLOAD,
            target_fps={"type": "number"},
            up_axis=UP_AXIS,
        ),
        import_upload,
        scope="write",
        unasked=False,
    ),
    Tool(
        "create_sample_project",
        "Give the person a small project to practise on: drawings of a harbour, some already labelled and some "
        "with stored suggestions to check, so it needs no model. If they have one in that workspace, it is "
        "returned as it is, with created=false. For someone new who wants to try VisioFirm.",
        parameters(
            org={
                "type": "string",
                "description": "Workspace slug; the workspace they are working in by default.",
            }
        ),
        create_sample_project,
        scope="write",
        unasked=True,
    ),
]
