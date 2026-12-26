"""Tools about the server itself: its version, its models and its ways of tracking."""

from __future__ import annotations

from pydantic import JsonValue

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import Tool, ToolContext, ToolResult
from visiofirm.agent.tools.parameters import parameters
from visiofirm.services.jobs import JobBackend


def tracking_methods(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import server_info

    offered = server_info.tracking_options()
    told = {"methods", "opencv_trackers", "sam_models"}
    if offered.opencv_missing:
        told |= {"opencv_missing", "opencv_hint"}
    return ToolResult(data=offered.model_dump(include=told))


def get_server_info(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services import abilities, server_info
    from visiofirm.version import __version__

    def able(jobs: JobBackend | None) -> dict[str, JsonValue]:
        return {
            "device": abilities.devices(jobs).model_dump(mode="json"),
            "models": abilities.models(jobs).model_dump(mode="json", exclude={"device"}),
        }

    data: dict[str, JsonValue] = {
        "version": __version__,
        "account": {"id": ctx.user.id, "username": ctx.user.username, "email": ctx.user.email},
        **able(ctx.jobs),
        "depth_models": [model.model_dump(mode="json") for model in server_info.depth_models()],
    }
    if ctx.jobs is not None and ctx.jobs.workers("preannotate") is not None:
        data["without_a_job"] = able(None)
    return ToolResult(data=data)


TOOLS: list[Tool] = [
    Tool(
        "list_tracking_methods",
        "Tracking methods this server can run: interpolate, cv2 with its OpenCV tracker types, sam2 with its models.",
        parameters(),
        tracking_methods,
    ),
    Tool(
        "get_server_info",
        "This VisioFirm server: its version, the account you act as, its processor or GPU, and the "
        "detection, segmentation, OCR and depth models it can run. Where separate workers run the jobs, device and "
        "models are theirs, and without_a_job has what the server itself can use on one image.",
        parameters(),
        get_server_info,
    ),
]
