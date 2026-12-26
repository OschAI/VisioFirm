"""The tool that exports a dataset."""

from __future__ import annotations

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import PROJECT, parameters


def export_dataset(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.exports import ExportRequest
    from visiofirm.services import kept_exports
    from visiofirm.services.exports.building import build_export

    repo = ctx.project(args, action="export")
    body = ExportRequest.model_validate(args.without("project"))
    kept = kept_exports.keep(repo, lambda folder: build_export(repo, body, folder))
    about = {"format": body.format, "ref": body.ref or "main", "size_bytes": kept.archive.stat().st_size}
    contents = kept.contents.model_dump() if kept.contents else None
    return ToolResult(
        data={**about, "contents": contents, "missing": kept.missing.model_dump(), "download_url": kept.url},
    )


TOOLS: list[Tool] = [
    Tool(
        "export_dataset",
        "Export the dataset and return a download link: in a format of its type (YOLO, COCO, PASCAL_VOC, CSV, "
        "MASK, KITTI_3D, NUSCENES...; list_annotation_types has each type's), in one format per task, or as "
        "VISIOFIRM_JSONL or VISIOFIRM_PARQUET with every task, item field, event, column and metadata. "
        'split_ratios e.g. {"train": 80, "val": 20} with split_choices ["train", "val"]. '
        "It has the annotated images and those approved as empty; contents says how many, and how many it left out.",
        parameters(
            ["project"],
            project=PROJECT,
            format={"type": "string", "description": "Every task's format; or give tasks."},
            tasks={
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": "Task key to its format, to export only those tasks.",
            },
            ref={
                "type": "string",
                "description": "A tag, branch or commit; main's current state by default.",
            },
            images={"type": "array", "items": {"type": "string"}},
            videos={"type": "array", "items": {"type": "string"}, "description": "Only these videos."},
            unannotated={
                "type": "boolean",
                "description": "Also the images that nobody annotated, without labels.",
            },
            split_choices={"type": "array", "items": {"type": "string"}},
            split_ratios={"type": "object", "additionalProperties": {"type": "number"}},
            extract_frames={
                "type": "boolean",
                "description": "Video: include the annotated frames as images.",
            },
            semantic={
                "type": "boolean",
                "description": "MASK_SEQUENCE: pixels hold the class instead of the object.",
            },
        ),
        export_dataset,
        aliases=("export",),
    ),
]
