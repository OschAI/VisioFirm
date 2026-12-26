"""Agent tools for persistent video tracks and their attributes."""

from __future__ import annotations

from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.parameters import FRAME, PROJECT, TASK, VIDEO, parameters
from visiofirm.schemas.tracks import TrackAttributeSet, TrackChanged, TrackCreate, TrackUpdate
from visiofirm.services import video_tracks, whole_tracks

_ATTRIBUTES = {
    "type": "object",
    "description": "Per-track attribute values, keyed by attribute key (scope: track).",
}


def spans_of(frames: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for frame in frames:
        if runs and frame == runs[-1][1] + 1:
            runs[-1][1] = frame
        else:
            runs.append([frame, frame])
    return runs


def list_tracks(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    video = repo.videos.get(args.integer("video_id"))
    out = []
    for track in video_tracks.list_tracks(repo, video.video_id):
        rows = repo.tracks.frame_rows(track.id)
        frames = sorted({row.frame_number for row in rows})
        out.append(
            {
                **track.model_dump(mode="json"),
                "annotation_frames": len({row.frame_number for row in rows if not row.is_prediction}),
                "prediction_frames": len({row.frame_number for row in rows if row.is_prediction}),
                "spans": spans_of(frames),
            }
        )
    return ToolResult(data={"video_id": video.video_id, "tracks": out})


def create_track(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    body = TrackCreate.model_validate(args.without("project", "video_id", "task"))
    track = video_tracks.create_track(repo, args.integer("video_id"), body, user_id=ctx.user.id)
    return ToolResult(data=track.model_dump(mode="json"))


def update_track(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    payload = args.only("label", "attributes")
    body = TrackUpdate.model_validate(payload)
    track = video_tracks.update_track(repo, args.integer("track_id"), body)
    return ToolResult(data=track.model_dump(mode="json"))


def _changed(done: TrackChanged) -> JSON:
    """The track that is left, and where it changed; the tags of the frames would fill a conversation."""
    track = done.track.model_dump(mode="json") if done.track is not None else None
    return {"track": track, "changed_spans": spans_of(sorted(done.etags))}


def split_track(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    track_id, at_frame = args.integer("track_id"), args.integer("at_frame")
    done = whole_tracks.split_track(repo, track_id, at_frame, user_id=ctx.user.id)
    return ToolResult(data=_changed(done))


def merge_tracks(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    done = whole_tracks.merge_tracks(repo, args.integer("track_id"), args.integer("into"))
    return ToolResult(data=_changed(done))


def delete_track(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    track_id = args.integer("track_id")

    def preview() -> JSON:
        track, rows = repo.tracks.get(track_id), repo.tracks.frame_rows(track_id)
        spans = spans_of(sorted({row.frame_number for row in rows}))
        return {"would_delete": len(rows), "label": track.label, "spans": spans}

    return confirm(
        args,
        preview,
        lambda: _changed(whole_tracks.delete_track(repo, track_id)),
        "delete a track with all its objects",
    )


def set_track_attribute(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    payload = args.only("key", "from_frame", "until")
    payload["value"] = args.get("value")
    body = TrackAttributeSet.model_validate(payload)
    result = video_tracks.set_track_attribute(repo, args.integer("track_id"), body)
    return ToolResult(data=result.model_dump(mode="json"))


TOOLS: list[Tool] = [
    Tool(
        "list_tracks",
        "A video's persistent tracks: id, label, per-track attribute values, and the frame spans they cover.",
        parameters(["project", "video_id"], project=PROJECT, video_id=VIDEO, task=TASK),
        list_tracks,
    ),
    Tool(
        "create_track",
        "Start a persistent track on a video for one class, optionally with per-track attribute values.",
        parameters(
            ["project", "video_id", "label"],
            project=PROJECT,
            video_id=VIDEO,
            label={"type": "string", "description": "A class of the project."},
            attributes=_ATTRIBUTES,
            task=TASK,
        ),
        create_track,
        scope="write",
        unasked=True,
    ),
    Tool(
        "update_track",
        "Change a track's label, which all its objects get, and/or its per-track attribute values.",
        parameters(
            ["project", "track_id"],
            project=PROJECT,
            track_id={"type": "integer"},
            label={"type": "string"},
            attributes=_ATTRIBUTES,
            task=TASK,
        ),
        update_track,
        scope="write",
        unasked=False,
    ),
    Tool(
        "split_track",
        "Split a track where it goes over to another object: what it has from at_frame on becomes a new track "
        "of the same class and values. All of it, or nothing.",
        parameters(
            ["project", "track_id", "at_frame"],
            project=PROJECT,
            track_id={"type": "integer"},
            at_frame={**FRAME, "description": "The first frame of the new track."},
        ),
        split_track,
        scope="write",
        unasked=True,
    ),
    Tool(
        "merge_tracks",
        "Put all objects of a track on another one of the same video and class, when both are one object; "
        "the first track is gone. Refused, with the frames, where both are on one.",
        parameters(
            ["project", "track_id", "into"],
            project=PROJECT,
            track_id={"type": "integer"},
            into={"type": "integer", "description": "The track that stays, and keeps its values."},
        ),
        merge_tracks,
        scope="write",
        unasked=False,
    ),
    Tool(
        "delete_track",
        "Delete a track with all its objects, suggestions too, on every frame of the video.",
        parameters(["project", "track_id"], project=PROJECT, track_id={"type": "integer"}),
        delete_track,
        scope="write",
        destructive=True,
    ),
    Tool(
        "set_track_attribute",
        "Set one attribute on a video track. A track-scoped attribute changes the whole track; a "
        "frame-scoped one changes from from_frame for this frame only (until='frame'), until the next "
        "change (until='next', the default), or to the end of the track (until='end'). Null clears it.",
        parameters(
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
        unasked=False,
    ),
]
