"""Videos, their tracks, and tracking through them."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from typing import Literal, get_args

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report_job
from visiofirm.cli.arguments import Commands, UsedWrongly, common, json_or_text, waits
from visiofirm.cli.server import handle
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.annotations import AnnotationIn
from visiofirm.schemas.tracks import TrackChanged
from visiofirm.sdk import Project

# As the API names them.
TrackingMethod = Literal["cv2", "interpolate", "sam2", "flow", "pose"]


def videos(args: argparse.Namespace) -> int:
    project = handle(args)
    rows = []
    for video in project.videos():
        frames = project.video_annotations(video.id).values()
        keyframes = sum(bool(group.annotations) for group in frames)
        tracked = sum(bool(group.predictions) for group in frames)
        rows.append([video.id, video.name, video.frame_count, f"{video.fps:g}", keyframes, tracked])
    console.table(["Id", "Video", "Frames", "fps", "Keyframes", "Tracked"], rows)
    return 0


def _last_frame(project: Project, video_id: int) -> int:
    for video in project.videos():
        if video.id == video_id:
            return video.frame_count - 1
    raise NotFound("Video not found", video_id=video_id)


def track(args: argparse.Namespace) -> int:
    """Track from the boxes saved on frames in the range: they are the keyframes."""
    method: TrackingMethod = args.method or ("flow" if args.kind == "keypoints" else "cv2")
    if args.kind != "keypoints" and method in ("flow", "pose"):
        raise UsedWrongly("flow and pose track keypoints: pass --kind keypoints")
    project = handle(args)
    end = _last_frame(project, args.video) if args.end is None else args.end
    seeds = [
        AnnotationIn.model_validate({**annotation.model_dump(exclude_none=True), "keyframe_frame": n})
        for n, group in project.video_annotations(args.video).items()
        if args.start <= n <= end
        for annotation in group.annotations
        if args.kind != "keypoints" or annotation.type == "keypoints"
    ]
    if not seeds:
        raise ValidationFailed("No saved annotation in the range to track from", start=args.start, end=end)
    job = project.track(
        args.video,
        start_frame=args.start,
        end_frame=end,
        annotations=seeds,
        method=method,
        kind=args.kind,
        tracker_type=args.tracker,
        use_keyframes=args.keyframes,
        sam_model=args.sam_model,
        pose_model=args.pose_model,
        device=args.device,
        output_type=args.output,
        bbox_padding_px=args.padding,
    )
    return report_job(
        job,
        args,
        "Tracking",
        lambda counts: (
            f"Tracked {counts.get('frames', 0)} frame(s); "
            f"{counts.get('stored', 0)} box(es) stored as suggestions"
        ),
    )


def tracks(args: argparse.Namespace) -> int:
    """A video's persistent tracks, with their labels and per-track attributes."""
    found = handle(args).tracks(args.video)
    if args.json:
        print_json(found)
        return 0
    rows = [
        [track.id, track.label, json.dumps(track.attributes, ensure_ascii=False), track.created_at or ""]
        for track in found
    ]
    console.table(["Id", "Track", "Attributes", "Created"], rows)
    return 0


def track_attr(args: argparse.Namespace) -> int:
    """Set an attribute on a track (the whole track, a frame, until the next change or to the end)."""
    value = json_or_text(args.value)
    if value == "null":
        value = None
    result = handle(args).set_track_attribute(
        args.track, args.key, value, from_frame=args.from_frame, until=args.until, task=args.task
    )
    if args.json:
        print_json(result)
        return 0
    console.success(
        f"Track {result.track_id}: {result.key} = {result.value!r} ({result.scope}, {result.updated} row(s))"
    )
    return 0


def _report(changed: TrackChanged, args: argparse.Namespace, done: str) -> int:
    if args.json:
        print_json(changed)
    else:
        console.success(f"{done} ({len(changed.etags)} frame(s))")
    return 0


def track_split(args: argparse.Namespace) -> int:
    """Put what a track has from a frame on to a new track."""
    changed = handle(args).split_track(args.track, args.at)
    new = changed.track.id if changed.track is not None else ""
    return _report(changed, args, f"Track {args.track} split at frame {args.at}: the rest is track {new}")


def track_merge(args: argparse.Namespace) -> int:
    """Put all of a track on another one."""
    changed = handle(args).merge_tracks(args.track, args.into)
    return _report(changed, args, f"Track {args.track} is part of track {args.into} now")


def track_delete(args: argparse.Namespace) -> int:
    """Delete a track with all its objects."""
    if not args.yes:
        raise UsedWrongly("track-delete removes the track's objects from every frame: add --yes to go ahead")
    return _report(handle(args).delete_track(args.track), args, f"Track {args.track} deleted")


def track_class(args: argparse.Namespace) -> int:
    """Give a whole track another class."""
    track = handle(args).update_track(args.track, label=args.label, task=args.task)
    if args.json:
        print_json(track)
    else:
        console.success(f"Track {track.id} is of the class {track.label} now")
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("videos", help="A video project's videos, with keyframe and tracked frame counts.")
    common(p)
    p.set_defaults(run=videos)

    p = sub.add_parser("track", help="Track objects or keypoints through a video from its saved keyframes.")
    common(p)
    p.add_argument("video", type=int, help="Video id, as `visiofirm videos` lists it.")
    p.add_argument("--from", dest="start", type=int, default=0, help="First frame (default 0).")
    p.add_argument("--to", dest="end", type=int, help="Last frame (default: the video's last).")
    p.add_argument("--kind", choices=["shape", "keypoints"], default="shape")
    p.add_argument("--method", choices=get_args(TrackingMethod))
    p.add_argument("--tracker", help="cv2: csrt, kcf, mil... (default: the best the server has).")
    p.add_argument("--keyframes", action="store_true", help="cv2: restart on every keyframe in the range.")
    p.add_argument("--sam-model", default="facebook/sam2.1-hiera-tiny")
    p.add_argument("--pose-model", default="yolo26n-pose.pt")
    p.add_argument("--output", choices=["bbox", "mask"], default="bbox", help="mask: outlines, with sam2.")
    p.add_argument("--padding", type=int, default=0, metavar="PX", help="Grow each keyframe's box by this.")
    p.add_argument("--device", choices=["auto", "cuda", "mps", "cpu"], default="auto")
    waits(p)
    p.set_defaults(run=track)

    p = sub.add_parser("tracks", help="A video's persistent tracks and their per-track attributes.")
    common(p)
    p.add_argument("video", type=int, help="Video id, as `visiofirm videos` lists it.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=tracks)

    p = sub.add_parser("track-attr", help="Set an attribute on a persistent video track.")
    common(p)
    p.add_argument("track", type=int, help="Track id, as `visiofirm tracks` lists it.")
    p.add_argument("key", help="Attribute key.")
    p.add_argument("value", help="Value as JSON, or a string.")
    p.add_argument("--from", dest="from_frame", type=int, help="First frame of a per-frame change.")
    p.add_argument("--until", choices=["next", "end", "frame"], default="next")
    p.add_argument("--task", help="The task holding the track's class (default: the first).")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=track_attr)

    _whole_tracks(sub)


def _whole_tracks(sub: Commands) -> None:
    p = _of_a_track(
        sub, "track-split", "Split a track at a frame: the rest becomes a new track.", track_split
    )
    p.add_argument("at", type=int, metavar="FRAME", help="First frame of the new track.")

    p = _of_a_track(sub, "track-merge", "Merge a track into another one of its class.", track_merge)
    p.add_argument("into", type=int, help="Id of the track that stays.")

    p = _of_a_track(sub, "track-delete", "Delete a track with its objects on every frame.", track_delete)
    p.add_argument("--yes", action="store_true", help="Go ahead.")

    p = _of_a_track(sub, "track-class", "Give a track, on every frame, another class.", track_class)
    p.add_argument("label", metavar="CLASS", help="A class of the project.")
    p.add_argument("--task", help="The task holding the class (default: the first).")


def _of_a_track(
    sub: Commands, name: str, text: str, run: Callable[[argparse.Namespace], int]
) -> argparse.ArgumentParser:
    p = sub.add_parser(name, help=text)
    common(p)
    p.add_argument("track", type=int, help="Track id, as `visiofirm tracks` lists it.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=run)
    return p
