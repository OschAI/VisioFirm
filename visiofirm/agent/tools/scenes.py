"""Tools for 3D scenes: looking at them, boxing what stands in them, converting and levelling them."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, get_args

import numpy as np
from pydantic import TypeAdapter

from visiofirm.agent.tools.answers import box3d_out, brief
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import PROJECT, UP_AXIS, parameters
from visiofirm.domain import Annotation, AnnotationKind, Box3D, SceneUp, UpAxis
from visiofirm.errors import ValidationFailed

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.domain import ImageRecord


_BOX = TypeAdapter[dict[str, float]](dict[str, float])
_UP_AXIS = TypeAdapter[UpAxis](UpAxis)
_UP = TypeAdapter[SceneUp](SceneUp)


def view_scene(ctx: ToolContext, args: Arguments) -> ToolResult:
    import cv2

    from visiofirm.services.scenes import converting, views

    repo = ctx.project(args)
    image, header, positions = converting.scene_points(repo, args.text("image"))
    side = args.integer("max_side", 1024)
    view = views.top_view(header.levelled(positions[:: max(1, len(positions) // 2_000_000)]), None, side)
    items = repo.annotations.of_image(image.image_id)
    amber, green = (0, 176, 255), (80, 200, 80)
    picture = views.draw_boxes(
        view,
        [
            (f"#{a.annotation_id} {a.label}", header.level_box(a.box3d), amber if a.is_prediction else green)
            for a in items
            if a.box3d is not None
        ],
    )
    encoded = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
    briefs = [brief(a) for a in items]
    transform = {"pixels_per_metre": view.scale, "x_at_left": view.left, "z_at_top": view.top}
    note = (
        f"{args['image']} from above, levelled on its floor and coloured by height. In this picture "
        f"x = {view.left:.2f} + column / {view.scale:.2f} and z = {view.top:.2f} - row / {view.scale:.2f} "
        f"(metres); pass [x, z] to scene_box. Boxes and [x, y, z] points are in the file's own frame. "
        f"Green boxes are annotations, amber suggestions."
    )
    return ToolResult(
        text=note + "\nBoxes: " + json.dumps(briefs),
        data={
            "image": args.text("image"),
            "points": header.points,
            "bounds_min": list(header.bounds_min),
            "bounds_max": list(header.bounds_max),
            "transform": transform,
            "annotations": briefs,
        },
        images=[(encoded, "image/jpeg")],
    )


def _save_box(repo: ProjectRepository, image: ImageRecord, args: Arguments, box: Box3D) -> JSON:
    from visiofirm.services.annotating import proposals

    result: JSON = {"box3d": box3d_out(box)}
    if args.maybe_text("save_as_prediction"):
        item = Annotation(
            label=args.text("save_as_prediction"),
            kind=AnnotationKind.BOX3D,
            box3d=box,
            confidence=args.number("confidence", 1.0),
        )
        result["saved_as_prediction"] = proposals.put_predictions(
            repo, image.image_id, [item], replace_existing=False
        )[0]
    return result


def scene_box(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.scenes.converting import scene_points
    from visiofirm.services.scenes.fitting import click_in_scene

    repo = ctx.project(args, write=bool(args.maybe_text("save_as_prediction")))
    image, header, positions = scene_points(repo, args.text("image"))
    given = args.numbers("point")
    if len(given) == 2:
        # A point read off view_scene's levelled picture: the highest point in that column.
        x, z = given
        points = header.levelled(positions)
        column = points[np.hypot(points[:, 0] - x, points[:, 2] - z) < 0.05]
        if not len(column):
            raise ValidationFailed("No points at that x, z", x=x, z=z)
        at = np.array([x, float(np.min(column[:, 1])), z])
    else:
        at = header.level_point((given[0], given[1], given[2]))
    found = header.file_box(click_in_scene(header, positions, at))
    return ToolResult(data=_save_box(repo, image, args, found))


def fit_scene_box(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.scenes.converting import scene_points
    from visiofirm.services.scenes.fitting import fit_in_scene

    repo = ctx.project(args, write=bool(args.maybe_text("save_as_prediction")))
    image, header, positions = scene_points(repo, args.text("image"))
    fitted = fit_in_scene(header, positions, header.level_box(Box3D.from_values(args.read("box3d", _BOX))))
    return ToolResult(data=_save_box(repo, image, args, header.file_box(fitted)))


def convert_scene(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.scenes import converting, support

    repo = ctx.project(args, write=True)
    image = support.require_scene(repo, args.text("image"))
    job = converting.schedule(
        ctx.require_jobs(), repo, image.image_id, (args.maybe("up_axis", _UP_AXIS) or "auto")
    )
    return ToolResult(data={"job_id": job.id, "state": str(job.state), "hint": "Call wait_job with this id."})


def set_scene_up(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.scenes import converting, support

    repo = ctx.project(args, write=True)
    header = converting.set_up(
        repo, support.require_scene(repo, args.text("image")).image_id, args.read("up", _UP)
    )
    return ToolResult(data={"image": args.text("image"), "up_axis": header.up_axis})


TOOLS: list[Tool] = [
    Tool(
        "view_scene",
        "3D Scene projects: look at a point cloud or mesh from above, coloured by height, with each box's "
        "footprint drawn and labelled '#id label', levelled on its floor. The reply says how pixels map to "
        "x and z in metres, for scene_box; boxes stay in the file's own frame.",
        parameters(
            ["project", "image"],
            project=PROJECT,
            image={"type": "string", "description": "Scene filename within the project."},
            max_side={"type": "integer", "default": 1024},
        ),
        view_scene,
    ),
    Tool(
        "convert_scene",
        "3D Scene projects: convert a scene's file again, when its conversion failed or never ran. Boxes "
        "stay: they are in the file's own frame. Returns a job id for wait_job.",
        parameters(
            ["project", "image"],
            project=PROJECT,
            image={"type": "string", "description": "Scene filename within the project."},
            up_axis=UP_AXIS,
        ),
        convert_scene,
        scope="write",
        unasked=False,
    ),
    Tool(
        "set_scene_up",
        "3D Scene projects: level a scene's view on another up, when it lies on its side or upside down. Only "
        "the view turns: points and boxes keep their coordinates.",
        parameters(
            ["project", "image", "up"],
            project=PROJECT,
            image={"type": "string", "description": "Scene filename within the project."},
            up={
                "type": "string",
                "enum": [*get_args(UpAxis), "flip"],
                "description": "A file axis, auto to read it off the scan again, or flip to turn it over.",
            },
        ),
        set_scene_up,
        scope="write",
        unasked=False,
    ),
    Tool(
        "scene_box",
        "3D Scene projects: one click. Give a point on an object -- [x, y, z] in the file's frame, or [x, z] "
        "read off view_scene, which takes the highest point there -- and get the box fitted round it: the floor or "
        "table under it is set aside and the points joined to it are boxed. With save_as_prediction=<label> "
        "it is stored as a suggestion.",
        parameters(
            ["project", "image", "point"],
            project=PROJECT,
            image={"type": "string"},
            point={"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 3},
            save_as_prediction={"type": "string", "description": "Class label to store the box under."},
            confidence={"type": "number", "minimum": 0, "maximum": 1},
        ),
        scene_box,
        unasked=True,
        keeps_with="save_as_prediction",
    ),
    Tool(
        "fit_scene_box",
        "3D Scene projects: shrink or grow a box3d to the points inside it (and a little beyond), keeping its "
        "orientation. Use it to tighten a box before saving it.",
        parameters(
            ["project", "image", "box3d"],
            project=PROJECT,
            image={"type": "string"},
            box3d={"type": "object", "description": "{cx, cy, cz, length, width, height, yaw, pitch, roll}"},
            save_as_prediction={"type": "string"},
            confidence={"type": "number", "minimum": 0, "maximum": 1},
        ),
        fit_scene_box,
        unasked=True,
        keeps_with="save_as_prediction",
    ),
]
