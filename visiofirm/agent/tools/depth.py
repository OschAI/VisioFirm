"""Tools for photographs in 3D: depth maps, and boxes stood in them."""

from __future__ import annotations

from pydantic import TypeAdapter

from visiofirm.agent.tools.answers import box3d_out
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import DEVICE, IMAGE, PROJECT, parameters
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.errors import ValidationFailed

_POINTS = TypeAdapter[list[tuple[float, float]]](list[tuple[float, float]])


def estimate_depth(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.schemas.scenes import DepthRequest
    from visiofirm.services.depth import colours, maps

    if bool(args.maybe_text("image")) == args.flag("all_images"):
        raise ValidationFailed("Give image, or all_images=true for the whole project")
    request = DepthRequest.model_validate(args.only(*DepthRequest.model_fields))
    if args.flag("all_images"):
        job = maps.estimate_project(
            ctx.require_jobs(),
            ctx.project(args, write=True),
            model=request.model,
            device=request.device,
            refresh=request.refresh,
        )
        return ToolResult(
            data={"job_id": job.id, "state": str(job.state), "hint": "Call wait_job with this id."}
        )
    repo = ctx.project(args)
    image = repo.images.named(args.text("image"))
    stored = repo.depth.get(image.image_id)
    # Not told which model, it reads the depth map there is, whichever made it.
    named = "model" in args or request.refresh
    model = request.model if stored is None or named else stored.model
    found, record = maps.estimate_for_image(
        repo, image.path, model=model, device=request.device, refresh=request.refresh
    )
    camera = maps.stored_intrinsics(record)
    hfov = args.maybe_number("hfov")
    if hfov is not None:
        camera = maps.intrinsics_for_image(repo, image.image_id, image.width, image.height, hfov_degrees=hfov)
    return ToolResult(
        data={
            "image": args.text("image"),
            "model": record.model,
            "depth_range_m": [round(record.min_depth, 2), round(record.max_depth, 2)],
            "camera": None
            if camera is None
            else {"fx": camera.fx, "fy": camera.fy, "cx": camera.cx, "cy": camera.cy},
        },
        images=[(colours.preview_png(found), "image/png")] if args.flag("preview") else [],
    )


def lift_box3d(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import proposals
    from visiofirm.services.click_segment import SEGMENTER
    from visiofirm.services.depth.lifting import lift_mask, lift_object, lift_rect
    from visiofirm.storage import local_path

    save = args.maybe_text("save_as_prediction")
    repo = ctx.project(args, write=bool(save))
    if repo.tasks.current().type.kind is not AnnotationKind.BOX3D or repo.setup_type.media != "image":
        raise ValidationFailed("Lifting a box from a photograph needs a 3D Bounding Box project")
    image = repo.images.named(args.text("image"))
    rect = BBox.from_sequence(args.numbers("bbox"))
    model, device = args.maybe_text("model"), args.maybe_text("device") or "auto"
    outline = args.maybe("polygon", _POINTS)
    if outline:
        box3d = lift_mask(repo, image.path, outline, model=model, device=device)
    elif args.flag("fit_to_object", True):
        # The object's own pixels, not the rectangle's corners, decide its depth and heading.
        x1, y1, x2, y2 = rect.xyxy
        found = SEGMENTER.click(local_path(image.path), f"api-{ctx.user.id}", [], [], (x1, y1, x2, y2))
        box3d = lift_object(repo, image.path, found.mask, model=model, device=device)
    else:
        box3d = lift_rect(repo, image.path, rect, model=model, device=device)
    result: JSON = {"bbox": list(rect.xywh), "box3d": box3d_out(box3d)}
    if save:
        item = Annotation(
            label=save,
            kind=AnnotationKind.BOX3D,
            box=rect,
            box3d=box3d,
            confidence=args.number("confidence", 1.0),
        )
        result["saved_as_prediction"] = proposals.put_predictions(
            repo, image.image_id, [item], replace_existing=False
        )[0]
    return ToolResult(data=result)


TOOLS: list[Tool] = [
    Tool(
        "estimate_depth",
        "3D projects: the depth map of an image: the depth range in metres and the camera. One that is there "
        "is read, whichever model made it unless you name one; otherwise it is estimated and stored, which "
        "needs the right to write. lift_box3d needs it and computes it when missing; the first call loads "
        "the model. With all_images instead of image, every image without a depth map is estimated in the "
        "background.",
        parameters(
            ["project"],
            project=PROJECT,
            image=IMAGE,
            all_images={
                "type": "boolean",
                "description": "The whole project; returns a job id for wait_job.",
            },
            model={"type": "string", "description": "One of get_server_info's depth_models."},
            refresh={"type": "boolean", "description": "Estimate again even where a depth map is cached."},
            device=DEVICE,
            hfov={
                "type": "number",
                "minimum": 10,
                "maximum": 170,
                "description": "The lens's horizontal field of view in degrees, when you know it: the camera "
                "is worked out from it.",
            },
            preview={"type": "boolean", "description": "Also return the depth map as a picture."},
        ),
        estimate_depth,
        unasked=True,
        overwrites_with="refresh",
    ),
    Tool(
        "lift_box3d",
        "3D projects: stand a metric 3D box in a 2D box [x, y, w, h] (take it from detect). With "
        "fit_to_object the object is segmented inside the box first, so the 3D box follows its shape and "
        "heading. With save_as_prediction=<label> it is stored as a suggestion.",
        parameters(
            ["project", "image", "bbox"],
            project=PROJECT,
            image=IMAGE,
            bbox={"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            fit_to_object={"type": "boolean", "default": True},
            polygon={
                "type": "array",
                "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
                "minItems": 3,
                "description": "The object's outline [[x, y], ...], used instead of segmenting it.",
            },
            model={"type": "string", "description": "Depth model; the cached map's by default."},
            device=DEVICE,
            save_as_prediction={"type": "string", "description": "Class label to store the box under."},
            confidence={"type": "number", "minimum": 0, "maximum": 1},
        ),
        lift_box3d,
        unasked=True,
        keeps_with="save_as_prediction",
    ),
]
