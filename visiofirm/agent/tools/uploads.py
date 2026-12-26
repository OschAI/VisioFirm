"""Tools for the uploads waiting on the server."""

from __future__ import annotations

from pathlib import Path

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import UPLOAD, parameters


def upload_summary(upload_id: str, user_id: int) -> JSON:
    """What an upload holds, by kind: what the model is told instead of the files themselves."""
    from visiofirm.config import VALID_IMAGE_EXTENSIONS, VALID_SCENE_EXTENSIONS, VALID_VIDEO_EXTENSIONS
    from visiofirm.services.imports.files import ANNOTATION_SUFFIXES, ARCHIVE_SUFFIXES
    from visiofirm.services.uploads import UploadArea

    files = UploadArea.open(upload_id, user_id).files()
    kinds = {
        "images": {e.lower() for e in VALID_IMAGE_EXTENSIONS},
        "videos": VALID_VIDEO_EXTENSIONS,
        "scenes": VALID_SCENE_EXTENSIONS,
        "archives": ARCHIVE_SUFFIXES,
        "annotation_files": ANNOTATION_SUFFIXES,
    }
    counts = {k: sum(Path(f).suffix.lower() in suffixes for f in files) for k, suffixes in kinds.items()}
    return {"upload_id": upload_id, "files": len(files), **counts, "names": list(files)[:20]}


def inspect_upload(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.imports.preview import summary_of
    from visiofirm.services.uploads import UploadArea

    upload_id = args.text("upload_id")
    area = UploadArea.open(upload_id, ctx.user.id)
    found = summary_of(area.path, args.maybe_texts("classes") or [])
    return ToolResult(
        data={
            **upload_summary(upload_id, ctx.user.id),
            "unfinished_files": len(area.pending()),
            "annotations": found.model_dump(mode="json"),
        }
    )


def discard_upload(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.uploads import UploadArea

    upload_id = args.text("upload_id")

    def act() -> JSON:
        UploadArea.open(upload_id, ctx.user.id).discard()
        return {"discarded_upload": upload_id}

    return confirm(
        args,
        lambda: {"would_discard": upload_summary(upload_id, ctx.user.id)},
        act,
        "discard an upload",
        rehearsed=False,
    )


TOOLS: list[Tool] = [
    Tool(
        "inspect_upload",
        "What an upload holds before it is imported: its files by kind, files still arriving, and the "
        "classes its COCO and YOLO annotation files name, matched to the classes you give.",
        parameters(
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
        parameters(["upload_id"], upload_id=UPLOAD),
        discard_upload,
        scope="write",
        destructive=True,
    ),
]
