"""Agent tools for per-object attributes, keypoint skeletons and class keys."""

from __future__ import annotations

from visiofirm.agent.tools import CLASS_HOTKEY, JSON, PROJECT, Tool, ToolContext, ToolResult, _obj
from visiofirm.schemas import ClassSchemaIn
from visiofirm.services import class_schema


def set_attributes(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.errors import ValidationFailed

    repo = ctx.project(args, write=True, action="admin")
    payload = {key: args[key] for key in ("attributes", "skeleton", "hotkey") if key in args}
    if not payload:
        raise ValidationFailed("Give attributes, skeleton or hotkey to change")
    body = ClassSchemaIn.model_validate(payload)
    result = class_schema.set_class_schema(repo, str(args["class_name"]), body)
    return ToolResult(data=result.model_dump(mode="json"))


def get_attributes(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    wanted = [str(args["class_name"])] if args.get("class_name") else repo.classes()
    found = [class_schema.read_class_schema(repo, name).model_dump(mode="json") for name in wanted]
    return ToolResult(data={"classes": found})


W5_TOOLS: list[Tool] = [
    Tool(
        "get_attributes",
        "Each class's attribute schema (keys, types, options, required) and keypoint skeleton; with "
        "class_name, one class's. Read it before writing attributes or keypoints.",
        _obj(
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
        _obj(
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
    ),
]
