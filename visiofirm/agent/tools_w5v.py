"""Agent tools for persistent video tracks and their attributes."""

from __future__ import annotations

from visiofirm.agent.tools import FRAME, JSON, PROJECT, TASK, VIDEO, Tool, ToolContext, ToolResult, _obj
from visiofirm.schemas import TrackAttributeSet, TrackCreate, TrackUpdate
from visiofirm.services import video_tracks


def _spans(frames: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for frame in frames:
        if runs and frame == runs[-1][1] + 1:
            runs[-1][1] = frame
        else:
            runs.append([frame, frame])
    return runs


def list_tracks(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args)
    video = repo.require_video(int(args["video_id"]))
    out = []
    for track in video_tracks.list_tracks(repo, video.video_id):
        rows = repo.track_frame_rows(track.id)
        frames = sorted({row.frame_number for row in rows})
        out.append(
            {
                **track.model_dump(mode="json"),
                "annotation_frames": len({row.frame_number for row in rows if not row.is_prediction}),
                "prediction_frames": len({row.frame_number for row in rows if row.is_prediction}),
                "spans": _spans(frames),
            }
        )
    return ToolResult(data={"video_id": video.video_id, "tracks": out})


def create_track(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True)
    body = TrackCreate.model_validate(
        {k: v for k, v in args.items() if k not in ("project", "video_id", "task")}
    )
    track = video_tracks.create_track(repo, int(args["video_id"]), body, user_id=ctx.user.id)
    return ToolResult(data=track.model_dump(mode="json"))


def update_track(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True)
    payload = {k: args[k] for k in ("label", "attributes") if k in args}
    body = TrackUpdate.model_validate(payload)
    track = video_tracks.update_track(repo, int(args["track_id"]), body)
    return ToolResult(data=track.model_dump(mode="json"))


def set_track_attribute(ctx: ToolContext, args: JSON) -> ToolResult:
    repo = ctx.project(args, write=True)
    payload = {k: args[k] for k in ("key", "from_frame", "until") if k in args}
    payload["value"] = args.get("value")
    body = TrackAttributeSet.model_validate(payload)
    result = video_tracks.set_track_attribute(repo, int(args["track_id"]), body)
    return ToolResult(data=result.model_dump(mode="json"))


_ATTRIBUTES = {
    "type": "object",
    "description": "Per-track attribute values, keyed by attribute key (scope: track).",
}

W5V_TOOLS: list[Tool] = [
    Tool(
        "list_tracks",
        "A video's persistent tracks: id, label, per-track attribute values, and the frame spans they cover.",
        _obj(["project", "video_id"], project=PROJECT, video_id=VIDEO, task=TASK),
        list_tracks,
    ),
    Tool(
        "create_track",
        "Start a persistent track on a video for one class, optionally with per-track attribute values.",
        _obj(
            ["project", "video_id", "label"],
            project=PROJECT,
            video_id=VIDEO,
            label={"type": "string", "description": "A class of the project."},
            attributes=_ATTRIBUTES,
            task=TASK,
        ),
        create_track,
        scope="write",
    ),
    Tool(
        "update_track",
        "Change a track's label and/or its per-track attribute values.",
        _obj(
            ["project", "track_id"],
            project=PROJECT,
            track_id={"type": "integer"},
            label={"type": "string"},
            attributes=_ATTRIBUTES,
            task=TASK,
        ),
        update_track,
        scope="write",
    ),
    Tool(
        "set_track_attribute",
        "Set one attribute on a video track. A track-scoped attribute changes the whole track; a "
        "frame-scoped one changes from from_frame for this frame only (until='frame'), until the next "
        "change (until='next', the default), or to the end of the track (until='end'). Null clears it.",
        _obj(
            ["project", "track_id", "key"],
            project=PROJECT,
            track_id={"type": "integer"},
            key={"type": "string", "description": "Attribute key on the track's class."},
            value={"description": "The value; null clears the attribute."},
            from_frame={**FRAME, "description": "First frame of the change (per-frame attributes)."},
            until={
                "type": "string",
                "enum": ["next", "end", "frame"],
                "default": "next",
                "description": "How long a per-frame change lasts.",
            },
            task=TASK,
        ),
        set_track_attribute,
        scope="write",
    ),
]
