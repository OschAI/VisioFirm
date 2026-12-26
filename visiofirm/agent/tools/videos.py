"""Tools for videos: looking at frames, annotating them, and tracking from one to the next."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from visiofirm.agent.tools.answers import annotations_in, brief
from visiofirm.agent.tools.arguments import Arguments
from visiofirm.agent.tools.base import JSON, Tool, ToolContext, ToolResult
from visiofirm.agent.tools.confirming import confirm
from visiofirm.agent.tools.detect import detect_on
from visiofirm.agent.tools.parameters import (
    CLICK,
    DETECTION,
    DEVICE,
    FRAME,
    GEOMETRY,
    PROJECT,
    TASK,
    VIDEO,
    parameters,
)
from visiofirm.agent.tools.segment import clicked
from visiofirm.agent.tools.tracks import spans_of
from visiofirm.core import actor
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.errors import ValidationFailed
from visiofirm.services.etags import etag_of_rows

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.domain import VideoRecord
    from visiofirm.inference.tracking.methods import TrackKind, TrackSettings
    from visiofirm.services.jobs import JobHandle


def list_videos(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    out = []
    for video in repo.videos.all():
        groups = repo.videos.annotations(video.video_id)
        out.append(
            {
                "video_id": video.video_id,
                "name": video.name,
                "fps": video.fps,
                "frame_count": video.frame_count,
                "size": [video.width, video.height],
                "keyframes": sum(any(not a.is_prediction for a in g) for g in groups.values()),
                "tracked_frames": sum(any(a.is_prediction for a in g) for g in groups.values()),
            }
        )
    return ToolResult(data={"videos": out})


def get_video_tracks(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    video = repo.videos.get(args.integer("video_id"))
    keyframes: dict[str, list[int]] = {}
    tracked: dict[tuple[str, str], list[int]] = {}
    for n, group in sorted(repo.videos.annotations(video.video_id).items()):
        for label in {a.label for a in group if not a.is_prediction}:
            keyframes.setdefault(label, []).append(n)
        for key in {(a.label, a.origin or "model") for a in group if a.is_prediction}:
            tracked.setdefault(key, []).append(n)
    return ToolResult(
        data={
            "video_id": video.video_id,
            "frame_count": video.frame_count,
            "fps": video.fps,
            "keyframes": keyframes,
            "tracked": [
                {"label": label, "origin": origin, "spans": spans_of(frames)}
                for (label, origin), frames in sorted(tracked.items())
            ],
        }
    )


def get_frame_annotations(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args)
    video = repo.videos.get(args.integer("video_id"))
    frame_number = args.integer("frame")
    rows = repo.videos.rows(video.video_id).get(frame_number, [])
    group = [Annotation.from_row(row) for row in rows]
    return ToolResult(
        data={
            "frame": frame_number,
            "etag": etag_of_rows(rows),
            "annotations": [brief(a) for a in group if not a.is_prediction],
            "predictions": [brief(a) for a in group if a.is_prediction],
        }
    )


def track_video(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.tracking.running import run_tracking

    repo = ctx.project(args, write=True)
    jobs = ctx.require_jobs()
    video = repo.videos.get(args.integer("video_id"))
    start, end = args.integer("start_frame"), args.integer("end_frame")
    if end < start:
        raise ValidationFailed("end_frame must not precede start_frame", start_frame=start, end_frame=end)
    settings = _track_settings(repo, args)
    keyframes = _seeds(repo, video, range(start, end + 1), settings.kind, args.integer("bbox_padding_px", 0))
    if not keyframes:
        raise ValidationFailed(
            "No saved annotation in the range to track from", start_frame=start, end_frame=end
        )
    who = actor.current()

    def work(handle: JobHandle) -> dict[str, int]:
        with actor.acting_as(who):
            outcome = run_tracking(repo, video, keyframes, end, settings, handle)
        return {"frames": outcome.frames, "stored": outcome.stored}

    job = jobs.submit("track", f"track:{repo.folder}:{video.video_id}", work, project=repo.folder)
    return ToolResult(
        data={
            "job_id": job.id,
            "state": str(job.state),
            "keyframes": sorted(keyframes),
            "hint": "Call wait_job with this id; tracked boxes arrive as suggestions (get_video_tracks).",
        }
    )


def _track_settings(repo: ProjectRepository, args: Arguments) -> TrackSettings:
    from visiofirm.inference.tracking.methods import TrackMethod, TrackSettings
    from visiofirm.inference.tracking.opencv import opencv_tracker
    from visiofirm.inference.tracking.sam2 import OutputType

    points = args.maybe_text("kind") == "keypoints"
    method = args.maybe("method", TypeAdapter[TrackMethod](TrackMethod)) or ("flow" if points else "cv2")
    drawn: OutputType = "mask" if repo.tasks.current().type.kind is AnnotationKind.POLYGON else "bbox"
    settings = TrackSettings(
        method=method,
        kind="keypoints" if points else "shape",
        tracker_type=args.maybe_text("tracker_type"),
        use_keyframes=args.flag("use_keyframes"),
        output_type=args.maybe("output_type", TypeAdapter[OutputType](OutputType)) or drawn,
        sam_model=args.maybe_text("sam_model") or "facebook/sam2.1-hiera-tiny",
        pose_model=args.maybe_text("pose_model") or "yolo26n-pose.pt",
        device=args.maybe_text("device") or "auto",
    )
    if settings.method == "cv2":
        opencv_tracker(settings.tracker_type)
    return settings


def _seeds(
    repo: ProjectRepository, video: VideoRecord, frames: range, kind: TrackKind, padding: int
) -> dict[int, list[Annotation]]:
    """What people saved on these frames, by frame: the agent never invents what to track."""
    found = {}
    for number, group in repo.videos.annotations(video.video_id).items():
        saved = [a for a in group if not a.is_prediction] if number in frames else []
        if kind == "keypoints":
            seeds = [a for a in saved if a.kind is AnnotationKind.KEYPOINTS]
        else:
            seeds = [_boxed(a, a.bounds, video, padding) for a in saved if a.bounds]
        if seeds:
            found[number] = seeds
    return found


def _boxed(a: Annotation, bounds: BBox, video: VideoRecord, padding: int) -> Annotation:
    box = bounds.padded(padding, bounds=(video.width, video.height)) if padding else bounds
    return Annotation(
        label=a.label, kind=AnnotationKind.RECT, box=box, track_id=a.track_id, attributes=a.attributes
    )


def set_frame_annotations(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.annotating import saving

    repo = ctx.project(args, write=True)
    video_id, frame_number = args.integer("video_id"), args.integer("frame")
    items = annotations_in(repo, args, "annotations") if "annotations" in args else []
    draft = args.flag("draft")
    current = repo.videos.annotations(video_id).get(frame_number, [])

    def act() -> JSON:
        saved, tag = saving.save_frame(
            repo,
            video_id,
            frame_number,
            items,
            user_id=ctx.user.id,
            mark_reviewed=args.flag("mark_reviewed", True),
            draft=draft,
            if_match=args.maybe_text("if_match"),
        )
        return {"frame": frame_number, "saved": saved, "etag": tag}

    return confirm(
        args,
        lambda: {
            "frame": frame_number,
            "would_replace": [brief(a) for a in current],
            "with": [brief(a) for a in items],
        },
        act,
        "replace this frame's annotations and predictions",
    )


def frame_file(repo: ProjectRepository, video_id: int, frame_number: int) -> Path:
    """One video frame as a JPEG on disk: the models read files.

    Cached under the temporary folder, so looking at a frame, detecting on it
    and segmenting it decode the video once.
    """
    from visiofirm.config import get_settings
    from visiofirm.services.media.frame_image import extract_frame_image
    from visiofirm.services.media.frame_times import clip_of

    video = repo.videos.get(video_id)
    if not 0 <= frame_number < max(video.frame_count, 1):
        raise ValidationFailed("No such frame", frame=frame_number, frame_count=video.frame_count)
    target = get_settings().tmp_dir / "video_frames" / str(repo.project_id) / f"{video_id}-{frame_number}.jpg"
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        encoded = extract_frame_image(clip_of(repo, video), frame_number, video.width, video.height)
        target.write_bytes(encoded.getvalue())
    return target


def view_frame(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.render import render

    repo = ctx.project(args)
    video_id, frame_number = args.integer("video_id"), args.integer("frame")
    path = frame_file(repo, video_id, frame_number)
    items = repo.videos.annotations(video_id).get(frame_number, [])
    data, transform = render(
        str(path),
        items,
        max_side=args.integer("max_side", 1024),
        crop=args.maybe_numbers("crop"),
        style=repo.project.info().annotation_style,
    )
    briefs = [brief(a) for a in items]
    return ToolResult(
        text=f"Frame {frame_number} of video {video_id}. Boxes are labelled '#id label [confidence]'; "
        f"rendered at scale {transform['scale']:.3f}; coordinates in tools are frame pixels.\n"
        f"Annotations: {json.dumps(briefs)}",
        data={"video_id": video_id, "frame": frame_number, "annotations": briefs, "transform": transform},
        images=[(data, "image/jpeg")],
    )


def detect_frame(ctx: ToolContext, args: Arguments) -> ToolResult:
    repo = ctx.project(args, write=True)
    path = frame_file(repo, args.integer("video_id"), args.integer("frame"))
    found = detect_on(repo, str(path), args)
    return ToolResult(
        data={
            "frame": args.integer("frame"),
            "detections": [brief(a) for a in found],
            "hint": "Keep the right ones with set_frame_annotations, then track_video from that keyframe.",
        }
    )


def segment_frame(ctx: ToolContext, args: Arguments) -> ToolResult:
    from visiofirm.services.outlines import mask_to_polygon

    repo = ctx.project(args)
    found = clicked(ctx, str(frame_file(repo, args.integer("video_id"), args.integer("frame"))), args)
    polygon = mask_to_polygon(found.mask)
    if polygon is None:
        raise ValidationFailed("Nothing was found there")
    return ToolResult(
        data={
            "bbox": [round(v, 1) for v in polygon.bbox.xywh],
            "segmentation": [round(v, 1) for v in polygon.points],
            "score": round(found.score, 3),
        }
    )


TOOLS: list[Tool] = [
    Tool(
        "list_videos",
        "The videos of a video project: id, fps, frame count, size, and how many frames carry "
        "keyframes (boxes a person drew) and tracked boxes.",
        parameters(["project"], project=PROJECT),
        list_videos,
    ),
    Tool(
        "get_video_tracks",
        "A video's tracks at a glance: per class, the keyframe frame numbers, and the frame spans "
        "[first, last] holding tracked suggestions with their origin (tracker:interpolate, tracker:csrt, tracker:sam2...).",
        parameters(["project", "video_id"], project=PROJECT, video_id=VIDEO, task=TASK),
        get_video_tracks,
    ),
    Tool(
        "get_frame_annotations",
        "The boxes on one frame of a video: annotations (keyframes) and suggestions (tracked), with ids.",
        parameters(["project", "video_id", "frame"], project=PROJECT, video_id=VIDEO, frame=FRAME, task=TASK),
        get_frame_annotations,
    ),
    Tool(
        "track_video",
        "Track objects through a video from the annotations people saved (keyframes) between start_frame "
        "and end_frame. kind shape: method interpolate blends boxes between keyframes; cv2 runs an OpenCV "
        "tracker; sam2 follows masks with SAM 2.1. kind keypoints: interpolate blends joints per point; "
        "flow follows each joint with Lucas-Kanade optical flow, snapping to keyframes; pose runs a YOLO-pose "
        "model and associates detections by OKS. Results replace the tracked labels' suggestions in the range; "
        "returns a job id for wait_job.",
        parameters(
            ["project", "video_id", "start_frame", "end_frame"],
            project=PROJECT,
            video_id=VIDEO,
            start_frame=FRAME,
            end_frame=FRAME,
            kind={
                "type": "string",
                "enum": ["shape", "keypoints"],
                "default": "shape",
                "description": "keypoints tracks skeleton joints instead of boxes.",
            },
            method={
                "type": "string",
                "enum": ["interpolate", "cv2", "sam2", "flow", "pose"],
                "description": "shape: cv2, interpolate or sam2 (default cv2); keypoints: interpolate, flow or pose (default flow).",
            },
            tracker_type={
                "type": "string",
                "description": "See list_tracking_methods; without it the best there is: csrt, if it is there.",
            },
            use_keyframes={"type": "boolean", "default": False},
            sam_model={"type": "string", "default": "facebook/sam2.1-hiera-tiny"},
            pose_model={"type": "string", "default": "yolo26n-pose.pt"},
            device=DEVICE,
            output_type={
                "type": "string",
                "enum": ["bbox", "mask"],
                "description": "Store boxes, or with sam2 outlines; the project's kind by default.",
            },
            bbox_padding_px={
                "type": "integer",
                "minimum": 0,
                "description": "Grow each keyframe's box by this before tracking.",
            },
        ),
        track_video,
        scope="write",
        unasked=False,
    ),
    Tool(
        "set_frame_annotations",
        "Correct one frame of a video: replace its annotations with these (it becomes a keyframe) and drop "
        "its suggestions. Prefer boxes from get_frame_annotations, moved, over coordinates you estimate.",
        parameters(
            ["project", "video_id", "frame", "annotations"],
            project=PROJECT,
            video_id=VIDEO,
            frame=FRAME,
            annotations={"type": "array", "items": GEOMETRY},
            task=TASK,
            if_match={"type": "string", "description": "The etag from get_frame_annotations."},
            mark_reviewed={"type": "boolean", "default": True},
            draft={
                "type": "boolean",
                "description": "Work in progress: items with a confidence stay suggestions, and the frame is "
                "not marked reviewed. Suggestions you leave out are dropped.",
            },
        ),
        set_frame_annotations,
        scope="write",
        destructive=True,
    ),
    Tool(
        "view_frame",
        "Look at one frame of a video with its boxes and masks drawn, labelled '#id label confidence'.",
        parameters(
            ["project", "video_id", "frame"],
            project=PROJECT,
            video_id=VIDEO,
            frame=FRAME,
            crop={"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            max_side={"type": "integer", "default": 1024},
        ),
        view_frame,
    ),
    Tool(
        "detect_frame",
        "Run the open-vocabulary detector on one video frame (same prompts as detect); nothing is saved. "
        "Save the right detections as that frame's keyframe with set_frame_annotations, then track_video. "
        "Needs the right to annotate: a viewer is refused.",
        parameters(
            ["project", "video_id", "frame"],
            project=PROJECT,
            video_id=VIDEO,
            frame=FRAME,
            **DETECTION,
            task=TASK,
        ),
        detect_frame,
    ),
    Tool(
        "segment_frame",
        "Segment the object at points or inside a box [x, y, w, h] on one video frame; returns its mask as a "
        "polygon ('segmentation') and bounds. Nothing is saved: pass it to set_frame_annotations.",
        parameters(
            ["project", "video_id", "frame"],
            project=PROJECT,
            video_id=VIDEO,
            frame=FRAME,
            **CLICK,
        ),
        segment_frame,
    ),
]
