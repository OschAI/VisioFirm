"""Tools for suggestions: proposing them, one by one or with a model, accepting and discarding them."""

from __future__ import annotations

from dataclasses import replace

from pydantic import TypeAdapter

from visiofirm.agent.tools.annotations import scope_of
from visiofirm.agent.tools.answers import annotations_in, image_id_of
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import (
    DEVICE,
    GEOMETRY,
    IMAGE,
    PROJECT,
    SCOPE,
    TASK,
    VIDEO,
    parameters,
)
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.base import BOX_THRESHOLD

_LABELS = TypeAdapter[dict[str, str]](dict[str, str])


def run_preannotation(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.predictions import PreannotateRequest
    from visiofirm.services.preannotate.running import start_preannotation

    repo = ctx.project(args, write=True)
    given = args.only(*PreannotateRequest.model_fields)
    request = PreannotateRequest.model_validate(given)
    job = start_preannotation(ctx.require_jobs(), repo, request, ctx.user.id)
    return ToolResult(
        data={
            "job_id": job.id,
            "state": str(job.state),
            "hint": "Call wait_job with this id; results arrive as suggestions.",
        }
    )


def write_predictions(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import proposals

    repo = ctx.project(args, write=True)
    image_id = image_id_of(repo, args.text("image"))
    items = annotations_in(repo, args, "predictions") if "predictions" in args else []
    saved, tag = proposals.put_predictions(
        repo,
        image_id,
        items,
        replace_existing=args.flag("replace"),
        if_match=args.maybe_text("if_match"),
        origin=args.maybe_text("origin"),
        run_id=args.maybe_text("run_id"),
        run_parameters={"tool": "write_predictions", "replace": args.flag("replace")},
    )
    return ToolResult(data={"saved": saved, "etag": tag, "image": args.text("image")})


LEAST_SURE = {
    "type": "number",
    "description": "Only suggestions this sure: 0.5 when left out, no limit when annotation_ids names them.",
}


def accept_predictions(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import proposals

    repo = ctx.project(args, write=True, action="review")
    chosen = scope_of(repo, args)
    sure = proposals.least_sure(args.maybe_number("min_confidence"), chosen.annotation_ids)
    scope = replace(chosen, min_confidence=sure, video_id=args.maybe_integer("video_id"))
    return confirm(
        args,
        lambda: {**proposals.accept(repo, scope, dry_run=True), "min_confidence": sure},
        lambda: proposals.accept(repo, scope),
        "promote suggestions to accepted annotations",
        rehearsed=False,
    )


def discard_predictions(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import proposals

    repo = ctx.project(args, write=True)
    scope = replace(scope_of(repo, args), max_confidence=args.maybe_number("max_confidence"))
    return confirm(
        args,
        lambda: proposals.discard(repo, scope, dry_run=True),
        lambda: proposals.discard(repo, scope),
        "delete predictions",
        rehearsed=False,
    )


def classify_images(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import proposals

    repo = ctx.project(args, write=True)
    if repo.tasks.current().type.kind is not AnnotationKind.CLASSIFICATION:
        raise ValidationFailed("Only an image classification task has one class per image")
    classes = set(repo.classes.names())
    labels = args.read("labels", _LABELS)
    unknown = sorted(set(labels.values()) - classes)
    if unknown:
        raise ValidationFailed("Add these classes first (add_classes)", unknown=unknown)
    confidence = args.number("confidence", 1.0)
    from visiofirm.services import runs

    run = runs.record_write(
        repo,
        [],
        parameters={
            "tool": "classify_images",
            "classes": [*sorted(set(labels.values()))],
            "confidence": confidence,
        },
    )
    saved = 0
    for image, label in labels.items():
        item = Annotation(label=label, kind=AnnotationKind.CLASSIFICATION, confidence=confidence)
        saved += proposals.put_predictions(repo, image_id_of(repo, image), [item], run_id=run.id)[0]
    return ToolResult(data={"proposed": saved, "hint": "accept_predictions makes them the images' labels."})


TOOLS: list[Tool] = [
    Tool(
        "run_preannotation",
        "Start the detector over many images in the background (all unlabelled images, "
        "or the listed ones). Results are stored as suggestions. Returns a job id for wait_job.",
        parameters(
            ["project"],
            project=PROJECT,
            images={"type": "array", "items": {"type": "string"}},
            classes={"type": "array", "items": {"type": "string"}},
            prompt_map={"type": "object", "additionalProperties": {"type": "string"}},
            task=TASK,
            mode={
                "type": "string",
                "enum": ["zero-shot", "custom-model", "clip", "ocr"],
                "default": "zero-shot",
                "description": "'ocr' reads text regions on a Text Recognition (OCR) task.",
            },
            engine={
                "type": "string",
                "default": "auto",
                "description": "OCR mode: 'auto', 'rapidocr', 'doctr' or 'tesseract'.",
            },
            languages={
                "type": "array",
                "items": {"type": "string"},
                "description": "OCR mode: BCP-47 codes.",
            },
            granularity={"type": "string", "enum": ["word", "line", "block"], "default": "line"},
            box_threshold={"type": "number", "default": BOX_THRESHOLD},
            device=DEVICE,
            segmenter={
                "type": "string",
                "default": "auto",
                "description": "Segmentation projects: the model that outlines what the detector found, one of "
                "get_server_info's models; auto is SAM 2.1 tiny.",
            },
            model={
                "type": "string",
                "default": "tiny",
                "description": "'tiny' or 'base' (Grounding DINO), a YOLO weight, or on a Semantic Segmentation "
                "project a scene model: 'eomt-small-coco', 'eomt-large-ade', 'upernet-convnext-tiny', "
                "'segformer-b0-ade' or a yolo26*-sem weight.",
            },
        ),
        run_preannotation,
        scope="write",
        unasked=True,
        overwrites_with="images",
    ),
    Tool(
        "write_predictions",
        "Store proposed annotations on an image for a person to review (never overwrites "
        "human annotations). Prefer boxes from detect or segment over coordinates you estimate yourself.",
        parameters(
            ["project", "image", "predictions"],
            project=PROJECT,
            image=IMAGE,
            predictions={"type": "array", "items": GEOMETRY},
            task=TASK,
            replace={"type": "boolean", "description": "Drop this image's earlier suggestions first."},
            if_match={
                "type": "string",
                "description": "The etag from get_annotations, to refuse stale writes.",
            },
            origin={
                "type": "string",
                "description": "What proposed them, e.g. 'model:mine'; yourself by default.",
            },
            run_id={"type": "string", "description": "Add them to this model run (see list_runs)."},
        ),
        write_predictions,
        scope="write",
        unasked=True,
    ),
    Tool(
        "accept_predictions",
        "Accept suggestions: they become annotations (those from min_confidence up, or only "
        "some images / ids / classes / one origin, run or video). A review action: prefer leaving this to a person.",
        parameters(["project"], **SCOPE, video_id=VIDEO, min_confidence=LEAST_SURE),
        accept_predictions,
        scope="write",
        destructive=True,
    ),
    Tool(
        "discard_predictions",
        "Delete (reject) predictions: some images, ids, classes, an origin, a run, or below a confidence.",
        parameters(["project"], **SCOPE, max_confidence={"type": "number"}),
        discard_predictions,
        scope="write",
        destructive=True,
    ),
    Tool(
        "classify_images",
        'Classification projects: propose a class per image, e.g. {"img1.jpg": "cat"}. Stored as '
        "suggestions replacing earlier ones; accept_predictions makes them the labels. For a model's opinion "
        "first, detect on a classification project runs CLIP.",
        parameters(
            ["project", "labels"],
            project=PROJECT,
            labels={"type": "object", "additionalProperties": {"type": "string"}},
            confidence={"type": "number", "minimum": 0, "maximum": 1, "default": 1},
        ),
        classify_images,
        scope="write",
        unasked=True,
    ),
]
