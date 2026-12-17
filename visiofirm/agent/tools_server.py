"""Agent tools about the server itself: what it can run, and the uploads waiting on it."""

from __future__ import annotations

from visiofirm.agent.tools import (
    JSON,
    UPLOAD,
    Tool,
    ToolContext,
    ToolResult,
    _confirm,
    _obj,
    upload_summary,
)


def get_server_info(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm import __version__
    from visiofirm.api.v1 import depth, meta

    return ToolResult(
        data={
            "version": __version__,
            "account": meta.me(ctx.user).model_dump(include={"id", "username", "email"}),
            "device": meta.devices(ctx.user).model_dump(mode="json"),
            "models": meta.models(ctx.user).model_dump(mode="json", exclude={"device"}),
            "depth_models": [model.model_dump(mode="json") for model in depth.depth_catalogue()],
        }
    )


def inspect_upload(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1 import uploads

    upload_id = str(args["upload_id"])
    status = uploads.upload_status(upload_id, ctx.user)
    found = uploads.inspect_annotations(upload_id, ctx.user, ",".join(args.get("classes") or []))
    return ToolResult(
        data={
            **upload_summary(upload_id, ctx.user.id),
            "unfinished_files": len(status.pending_chunks),
            "annotations": found.model_dump(mode="json"),
        }
    )


def discard_upload(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.api.v1 import uploads

    upload_id = str(args["upload_id"])

    def act() -> JSON:
        uploads.discard_upload(upload_id, ctx.user)
        return {"discarded_upload": upload_id}

    return _confirm(
        args,
        lambda: {"would_discard": upload_summary(upload_id, ctx.user.id)},
        act,
        "discard an upload",
        rehearsed=False,
    )


SERVER_TOOLS: list[Tool] = [
    Tool(
        "get_server_info",
        "This VisioFirm server: its version, the account you act as, its processor or GPU, and the "
        "detection, segmentation, OCR and depth models it can run.",
        _obj(),
        get_server_info,
    ),
    Tool(
        "inspect_upload",
        "What an upload holds before it is imported: its files by kind, files still arriving, and the "
        "classes its COCO and YOLO annotation files name, matched to the classes you give.",
        _obj(
            ["upload_id"],
            upload_id=UPLOAD,
            classes={
                "type": "array",
                "items": {"type": "string"},
                "description": "The project's classes, to see which names match.",
            },
        ),
        inspect_upload,
    ),
    Tool(
        "discard_upload",
        "Delete an upload that was not imported, with its files.",
        _obj(["upload_id"], upload_id=UPLOAD),
        discard_upload,
        scope="write",
        destructive=True,
    ),
]
