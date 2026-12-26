"""Tools for a project's classes: their names and order, how they look, their attributes and skeletons."""

from __future__ import annotations

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import CLASS_HOTKEY, PROJECT, TASK, parameters
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.classes import ClassSchemaIn
from visiofirm.services import class_schema
from visiofirm.services.project_schema.reading import schema_version


def add_classes(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True, annotates=False)
    added = repo.classes.add(args.texts("classes"))
    return ToolResult(data={"added": added, "classes": repo.classes.names()})


def rename_class(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import class_changes

    repo = ctx.project(args, write=True, action="admin")
    old, new = args.text("name"), args.text("new_name")

    def preview() -> JSON:
        return {"would_relabel": class_changes.rename_class(repo, old, new, dry_run=True)}

    def act() -> JSON:
        return {
            "relabelled": class_changes.rename_class(repo, old, new),
            "classes": repo.classes.names(),
        }

    return confirm(args, preview, act, f"rename {old} -> {new}", rehearsed=False)


def merge_classes(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import class_changes

    repo = ctx.project(args, write=True, action="admin")
    sources, target = args.texts("sources"), args.text("target")

    def act() -> JSON:
        return {
            "relabelled": class_changes.merge_classes(repo, sources, target),
            "classes": repo.classes.names(),
        }

    def preview() -> JSON:
        return {"would_relabel": class_changes.merge_classes(repo, sources, target, dry_run=True)}

    return confirm(args, preview, act, f"merge {sources} into {target}", rehearsed=False)


def delete_class(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import class_changes

    repo = ctx.project(args, write=True, action="admin")

    name, remove_too = args.text("name"), args.flag("delete_annotations")

    def act() -> JSON:
        return {
            "deleted_annotations": class_changes.delete_class(repo, name, delete_annotations=remove_too),
            "classes": repo.classes.names(),
        }

    def preview() -> JSON:
        used = class_changes.delete_class(repo, name, delete_annotations=remove_too, dry_run=True)
        found: JSON = {"usage": repo.classes.usage(name), "would_remove_class": name}
        if remove_too:
            found |= {"would_delete": used, "by_class": {name: used}}
        return found

    return confirm(args, preview, act, f"delete class {name}", rehearsed=False)


def reorder_classes(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    return ToolResult(data={"classes": repo.classes.reorder(args.texts("classes"))})


def set_class_style(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.projects import ClassStyle
    from visiofirm.services import project_settings

    repo = ctx.project(args, write=True, action="settings", annotates=False)
    changes = ClassStyle.model_validate(
        args.only("stroke_color", "fill_color", "stroke_width", "fill_opacity", "render_mode")
    )
    name = args.maybe_text("class")
    if name is not None and name not in repo.classes.names():
        raise NotFound("No such class", name=name, classes=repo.classes.names())
    data: JSON = {"class": name or "defaults"}
    if "hotkey" in args:
        if name is None:
            raise ValidationFailed("A hotkey picks one class: name it")
        # Part of the schema rather than the layout, so it takes the permission a class edit does.
        repo = ctx.project(args, write=True, action="admin")
        wanted = ClassSchemaIn(hotkey=args.maybe_text("hotkey"))  # null: none from now on
        data["hotkey"] = class_schema.set_class_schema(repo, name, wanted)[0].hotkey
    style = project_settings.set_class_style(repo, name, changes)
    return ToolResult(data={**data, "style": style.model_dump(exclude_none=True)})


def set_attributes(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True, action="admin")
    payload = args.only("attributes", "skeleton", "hotkey")
    if not payload:
        raise ValidationFailed("Give attributes, skeleton or hotkey to change")
    body = ClassSchemaIn.model_validate(payload)
    stored, version = class_schema.set_class_schema(
        repo, args.text("class_name"), body, if_match=args.maybe_text("if_match")
    )
    return ToolResult(data=stored.model_dump(mode="json") | {"version": version})


def get_attributes(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    version = schema_version(repo)  # first: what is read is no older
    wanted = [args.text("class_name")] if args.maybe_text("class_name") else repo.classes.names()
    found = [class_schema.read_class_schema(repo, name).model_dump(mode="json") for name in wanted]
    return ToolResult(data={"classes": found, "version": version})


TOOLS: list[Tool] = [
    Tool(
        "add_classes",
        "Add classes to a project (to its first task, or to 'task').",
        parameters(
            ["project", "classes"],
            project=PROJECT,
            classes={"type": "array", "items": {"type": "string"}},
            task=TASK,
        ),
        add_classes,
        scope="write",
        unasked=False,
    ),
    Tool(
        "rename_class",
        "Rename a class and relabel everything carrying it.",
        parameters(
            ["project", "name", "new_name"],
            project=PROJECT,
            name={"type": "string"},
            new_name={"type": "string"},
            task=TASK,
        ),
        rename_class,
        scope="write",
        destructive=True,
    ),
    Tool(
        "merge_classes",
        "Fold some classes into one (e.g. van -> car) across all annotations.",
        parameters(
            ["project", "sources", "target"],
            project=PROJECT,
            sources={"type": "array", "items": {"type": "string"}},
            target={"type": "string"},
            task=TASK,
        ),
        merge_classes,
        scope="write",
        destructive=True,
    ),
    Tool(
        "delete_class",
        "Delete a class (and, with delete_annotations, its annotations).",
        parameters(
            ["project", "name"],
            project=PROJECT,
            name={"type": "string"},
            delete_annotations={"type": "boolean"},
            task=TASK,
        ),
        delete_class,
        scope="write",
        destructive=True,
    ),
    Tool(
        "reorder_classes",
        "Put a project's classes in a new order (every class, once); it numbers them in a YOLO export.",
        parameters(
            ["project", "classes"],
            project=PROJECT,
            classes={"type": "array", "items": {"type": "string"}},
            task=TASK,
        ),
        reorder_classes,
        scope="write",
        unasked=False,
    ),
    Tool(
        "set_class_style",
        "Change how one class (or, without class, every class by default) is drawn in the editor: "
        "stroke_color and fill_color '#rrggbb', stroke_width, fill_opacity 0-1, render_mode; and the hotkey that "
        "picks a class. Other settings stay.",
        parameters(
            ["project"],
            project=PROJECT,
            **{"class": {"type": "string", "description": "Class name; omit for the defaults."}},
            stroke_color={"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
            fill_color={"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
            stroke_width={"type": "number", "minimum": 0},
            fill_opacity={"type": "number", "minimum": 0, "maximum": 1},
            render_mode={"type": "string", "enum": ["outline", "fill", "outline_fill"]},
            hotkey=CLASS_HOTKEY,
        ),
        set_class_style,
        scope="write",
        unasked=False,
    ),
    Tool(
        "get_attributes",
        "Each class's attribute schema (keys, types, options, required) and keypoint skeleton; with "
        "class_name, one class's. Read it before writing attributes or keypoints.",
        parameters(
            ["project"],
            project=PROJECT,
            class_name={"type": "string", "description": "Only this class."},
            task={
                "type": "string",
                "description": "Key of the task holding the classes; the first when omitted.",
            },
        ),
        get_attributes,
    ),
    Tool(
        "set_attributes",
        "Set a class's attribute schema, keypoint skeleton and/or hotkey: attributes is a list of "
        "{key, type: select|multi|bool|number|text, options, default, required, scope, hotkey}; "
        "skeleton is a template object, the preset 'coco17', or null to clear it.",
        parameters(
            ["project", "class_name"],
            project=PROJECT,
            class_name={"type": "string", "description": "The class to change."},
            task={
                "type": "string",
                "description": "Key of the task holding the class; the first when omitted.",
            },
            attributes={
                "type": "array",
                "description": "The class's attributes, replacing its list; [] clears them.",
                "items": {
                    "type": "object",
                    "properties": {
                        "key": {"type": "string"},
                        "type": {"type": "string", "enum": ["select", "multi", "bool", "number", "text"]},
                        "options": {"type": "array", "items": {"type": "string"}},
                        "default": {},
                        "required": {"type": "boolean"},
                        "scope": {"type": "string", "enum": ["track", "frame"]},
                        "hotkey": {"type": "string", "pattern": "^[1-9]$"},
                    },
                    "required": ["key", "type"],
                },
            },
            hotkey=CLASS_HOTKEY,
            if_match={"type": "string", "description": "The version from get_attributes."},
            skeleton={
                "anyOf": [
                    {"type": "string", "enum": ["coco17"]},
                    {
                        "type": "object",
                        "description": "A skeleton template: points [{name, color}], edges [[a, b]], flip [[a, b]].",
                    },
                    {"type": "null"},
                ],
                "description": "A skeleton template, the preset 'coco17', or null to clear it.",
            },
        ),
        set_attributes,
        scope="write",
        unasked=False,
    ),
]
