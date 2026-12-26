"""Agent tools for image OCR: reading text, searching it, and the reading order."""

from __future__ import annotations

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import IMAGE, PROJECT, TASK, Parameter, parameters
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.ocr import OcrRequest

_REGION = {
    "type": "object",
    "description": "The part of the image to read: bbox [x, y, width, height] in pixels, or polygon "
    "[x1, y1, x2, y2, ...].",
    "properties": {
        "bbox": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
        "polygon": {"type": "array", "items": {"type": "number"}},
        "rotation": {"type": "number"},
    },
}
_REGION_OPTIONS: dict[str, Parameter] = {
    "engine": {
        "type": "string",
        "description": "OCR engine: auto (RapidOCR when installed), rapidocr, doctr or tesseract.",
    },
    "languages": {"type": "array", "items": {"type": "string"}, "description": "BCP-47 language codes."},
    "granularity": {"type": "string", "enum": ["word", "line", "block"]},
}


def _read(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import ocr

    repo = ctx.project(args)
    filename = args.text("image")
    record = repo.images.named(filename)
    payload = args.without("project", "image")
    request = OcrRequest.model_validate(payload)
    result = ocr.read_image(repo, record, request)
    return ToolResult(
        data={
            "image": result.image,
            "engine": result.engine,
            "text": result.text,
            "regions": [region.model_dump(mode="json") for region in result.regions],
        }
    )


def read_text(ctx: ToolContext, args: Arguments) -> ToolResult:
    return _read(ctx, args)


def ocr_region(ctx: ToolContext, args: Arguments) -> ToolResult:
    if not args.get("region"):
        raise ValidationFailed("ocr_region needs a region: bbox or polygon in pixels")
    return _read(ctx, args)


def search_text(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import ocr

    repo = ctx.project(args)
    found = ocr.search_text(
        repo,
        str(args.maybe_text("q") or ""),
        limit=args.integer("limit", 200),
        task=args.maybe_text("task") or None,
    )
    return ToolResult(data=found.model_dump(mode="json"))


def set_reading_order(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import ocr

    repo = ctx.project(args, write=True)
    filename = args.text("image")
    record = repo.images.named(filename)
    ids = args.maybe_integers("annotation_ids") or []
    result = ocr.set_reading_order(repo, record.image_id, ids, task=args.maybe_text("task"))
    return ToolResult(data=result.model_dump(mode="json"))


TOOLS: list[Tool] = [
    Tool(
        "read_text",
        "OCR: find and transcribe every text region on one image, in reading order. Runs a local engine "
        "(RapidOCR by default) synchronously; nothing is stored.",
        parameters(["project", "image"], project=PROJECT, image=IMAGE, task=TASK, **_REGION_OPTIONS),
        read_text,
    ),
    Tool(
        "ocr_region",
        "OCR: transcribe the text inside one region of an image, a bbox [x, y, width, height] or a polygon "
        "in pixels. Runs a local engine synchronously; nothing is stored.",
        parameters(
            ["project", "image", "region"],
            project=PROJECT,
            image=IMAGE,
            region=_REGION,
            task=TASK,
            **_REGION_OPTIONS,
        ),
        ocr_region,
    ),
    Tool(
        "search_text",
        "OCR: find every annotation and suggestion in a project whose transcription contains this text.",
        parameters(
            ["project", "q"],
            project=PROJECT,
            q={"type": "string", "description": "Text to look for, case-insensitive."},
            limit={"type": "integer", "minimum": 1, "maximum": 1000},
            task=TASK,
        ),
        search_text,
    ),
    Tool(
        "set_reading_order",
        "OCR: set an image's text regions' reading order, 1..n, from the annotation ids in the order given.",
        parameters(
            ["project", "image", "annotation_ids"],
            project=PROJECT,
            image=IMAGE,
            annotation_ids={"type": "array", "items": {"type": "integer"}, "minItems": 1},
            task=TASK,
        ),
        set_reading_order,
        scope="write",
        unasked=False,
    ),
]
