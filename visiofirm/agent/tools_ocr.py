"""Agent tools for image OCR: reading text, searching it, and the reading order."""

from __future__ import annotations

from visiofirm.agent.tools import IMAGE, JSON, PROJECT, TASK, Tool, ToolContext, ToolResult, _obj
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import OcrRequest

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


def _read(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import ocr

    repo = ctx.project(args)
    filename = str(args["image"])
    record = repo.require_image(repo.image_path(filename))
    payload = {k: v for k, v in args.items() if k not in ("project", "image")}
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


def read_text(ctx: ToolContext, args: JSON) -> ToolResult:
    return _read(ctx, args)


def ocr_region(ctx: ToolContext, args: JSON) -> ToolResult:
    if not args.get("region"):
        raise ValidationFailed("ocr_region needs a region: bbox or polygon in pixels")
    return _read(ctx, args)


def search_text(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import ocr

    repo = ctx.project(args)
    found = ocr.search_text(
        repo,
        str(args.get("q", "")),
        limit=int(args.get("limit", 200)),
        task=str(args["task"]) if args.get("task") else None,
    )
    return ToolResult(data=found.model_dump(mode="json"))


def set_reading_order(ctx: ToolContext, args: JSON) -> ToolResult:
    from visiofirm.services import ocr

    repo = ctx.project(args, write=True)
    filename = str(args["image"])
    record = repo.require_image(repo.image_path(filename))
    ids = [int(value) for value in args.get("annotation_ids", [])]
    result = ocr.set_reading_order(repo, record.image_id, ids, task=args.get("task"))
    return ToolResult(data=result.model_dump(mode="json"))


_REGION_OPTIONS = dict(
    engine={
        "type": "string",
        "description": "OCR engine: auto (RapidOCR when installed), rapidocr, doctr or tesseract.",
    },
    languages={"type": "array", "items": {"type": "string"}, "description": "BCP-47 language codes."},
    granularity={"type": "string", "enum": ["word", "line", "block"]},
)

OCR_TOOLS: list[Tool] = [
    Tool(
        "read_text",
        "OCR: find and transcribe every text region on one image, in reading order. Runs a local engine "
        "(RapidOCR by default) synchronously; nothing is stored.",
        _obj(["project", "image"], project=PROJECT, image=IMAGE, task=TASK, **_REGION_OPTIONS),
        read_text,
    ),
    Tool(
        "ocr_region",
        "OCR: transcribe the text inside one region of an image, a bbox [x, y, width, height] or a polygon "
        "in pixels. Runs a local engine synchronously; nothing is stored.",
        _obj(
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
        "OCR: find every annotation and prediction in a project whose transcription contains this text.",
        _obj(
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
        _obj(
            ["project", "image", "annotation_ids"],
            project=PROJECT,
            image=IMAGE,
            annotation_ids={"type": "array", "items": {"type": "integer"}, "minItems": 1},
            task=TASK,
        ),
        set_reading_order,
        scope="write",
    ),
]
