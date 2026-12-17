# visiofirm/tracker.py
"""Object tracking across the frames of a video.

Every method starts from keyframes: boxes a person drew on some frames.

* ``interpolate`` blends each object linearly from one keyframe to the next.
* ``cv2`` follows each box with an OpenCV tracker, forward from the first
  keyframe.  With ``use_keyframes`` it restarts on every later keyframe and
  spreads the drift it finds there back over the segment, so the track meets
  each keyframe exactly.
* ``sam2`` follows objects with SAM 2.1's video model from the earliest
  keyframe; every keyframe's boxes prompt it on their frame.

Results are stored as predictions with origin ``tracker:<method>`` so the
editor can tell them from the keyframes.  A run replaces the tracked labels'
predictions over its range; human annotations are never touched.
"""

from __future__ import annotations

import importlib.util
import json
import logging
from bisect import bisect
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, Protocol

import cv2
import numpy as np

from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, VideoRecord
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.inference.hub import SAM2_CHOICES, SAM2_MODELS

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services.jobs import JobHandle

logger = logging.getLogger(__name__)

TrackMethod = Literal["cv2", "interpolate", "sam2", "flow", "pose"]
TrackKind = Literal["shape", "keypoints"]
OutputType = Literal["bbox", "mask"]
Keyframes = Mapping[int, Sequence[Annotation]]
Tracks = dict[int, list[Annotation]]


class CvTracker(Protocol):
    """What the OpenCV trackers, current and legacy, have in common."""

    def init(self, image: np.ndarray, boundingBox: tuple[int, int, int, int]) -> object: ...

    def update(self, image: np.ndarray) -> tuple[bool, Sequence[float]]: ...


def _opencv_trackers() -> dict[str, Callable[[], CvTracker]]:
    """The trackers this cv2 build ships: the legacy ones only come with opencv-contrib."""
    candidates: dict[str, Callable[[], Callable[[], CvTracker]]] = {
        # Best first: CSRT and MedianFlow follow a change of scale, the rest keep the first box's size.
        "csrt": lambda: cv2.TrackerCSRT_create,
        "medianflow": lambda: cv2.legacy.TrackerMedianFlow_create,
        "kcf": lambda: cv2.TrackerKCF_create,
        "mil": lambda: cv2.TrackerMIL_create,
        "mosse": lambda: cv2.legacy.TrackerMOSSE_create,
        "boosting": lambda: cv2.legacy.TrackerBoosting_create,
        "tld": lambda: cv2.legacy.TrackerTLD_create,
    }
    available: dict[str, Callable[[], CvTracker]] = {}
    for name, resolve in candidates.items():
        try:
            available[name] = resolve()
        except AttributeError:
            logger.info("OpenCV tracker %s is not in this cv2 build", name)
    return available


OPENCV_TRACKERS = _opencv_trackers()
# Below this side some trackers fail an assertion (CSRT, MOSSE) or never return (MIL, Boosting).
MIN_TRACKED_SIDE = 8


def available_methods() -> list[TrackMethod]:
    """The methods this host can run: SAM 2.1 needs the inference extra, pose the ultralytics one."""
    sam = all(importlib.util.find_spec(name) is not None for name in ("torch", "transformers"))
    from visiofirm.inference.registry import ultralytics_installed

    return [
        "interpolate",
        "flow",
        *(["cv2"] if OPENCV_TRACKERS else []),
        *(["sam2"] if sam else []),
        *(["pose"] if ultralytics_installed() else []),
    ]


@dataclass(frozen=True, slots=True)
class TrackSettings:
    """How to track: the method and the options that apply to it."""

    method: TrackMethod = "cv2"
    kind: TrackKind = "shape"
    tracker_type: str = "csrt"
    use_keyframes: bool = False
    output_type: OutputType = "bbox"
    sam_model: str = SAM2_MODELS[0]
    pose_model: str = "yolo26n-pose.pt"
    device: str = "auto"

    def __post_init__(self) -> None:
        # Any other name would make the worker fetch or load an arbitrary model.
        if self.sam_model not in SAM2_CHOICES:
            raise ValidationFailed(
                "Unknown SAM 2 checkpoint", sam_model=self.sam_model, options=list(SAM2_MODELS)
            )
        if not str(self.pose_model).strip():
            raise ValidationFailed("A pose model weight is required", pose_model=self.pose_model)

    @property
    def origin(self) -> str:
        return f"tracker:{self.tracker_type if self.method == 'cv2' else self.method}"


# ---------------------------------------------------------------- geometry


def lerp(a: BBox, b: BBox, t: float) -> BBox:
    return BBox(*(p + t * (q - p) for p, q in zip(a.xywh, b.xywh)))


def _centre_distance(a: BBox, b: BBox) -> float:
    return abs(a.x + a.width / 2 - b.x - b.width / 2) + abs(a.y + a.height / 2 - b.y - b.height / 2)


def match(first: Sequence[Annotation], second: Sequence[Annotation]) -> list[tuple[int, int]]:
    """Pair the same objects on two frames: same label, nearest centre first.

    Index order cannot be trusted -- a person edits keyframes in any order --
    and an object missing from one side simply has no pair.
    """
    free = set(range(len(second)))
    pairs = []
    for i, a in enumerate(first):
        candidates = [j for j in free if second[j].label == a.label]
        if not candidates:
            continue
        j = min(candidates, key=lambda k: _centre_distance(a.box, second[k].box))
        free.discard(j)
        pairs.append((i, j))
    return pairs


def _tracked(
    label: str,
    box: BBox,
    *,
    track_id: int | None = None,
    attributes: str | None = None,
) -> Annotation:
    return Annotation(
        label=label,
        kind=AnnotationKind.RECT,
        box=box,
        confidence=1.0,
        track_id=track_id,
        attributes=attributes,
    )


def _kp_points(annotation: Annotation) -> list[list[float]]:
    from visiofirm.annotypes.keypoints import points_of

    return [list(point) for point in points_of(annotation)]


def _kp_annotation(
    label: str,
    points: Sequence[Sequence[float]],
    *,
    track_id: int | None = None,
    attributes: str | None = None,
) -> Annotation:
    """A predicted keypoints annotation: its box follows the labelled joints."""
    from visiofirm.annotypes.keypoints import _bbox_of

    triples = [(float(p[0]), float(p[1]), int(p[2])) for p in points]
    box = _bbox_of(triples)
    geometry = json.dumps(
        {"points": [[float(x), float(y), int(v)] for x, y, v in triples]}, separators=(",", ":")
    )
    return Annotation(
        label=label,
        kind=AnnotationKind.KEYPOINTS,
        box=box,
        geometry=geometry,
        confidence=1.0,
        track_id=track_id,
        attributes=attributes,
    )


def _interpolate_points(
    first: Sequence[Sequence[float]], second: Sequence[Sequence[float]], t: float
) -> list[list[float]]:
    """Linear per joint; a joint hidden in both stays hidden; occlusion follows the earlier keyframe."""
    size = max(len(first), len(second))
    out: list[list[float]] = []
    for index in range(size):
        a = first[index] if index < len(first) else (0.0, 0.0, 0)
        b = second[index] if index < len(second) else (0.0, 0.0, 0)
        ax, ay, av = float(a[0]), float(a[1]), int(a[2])
        bx, by, bv = float(b[0]), float(b[1]), int(b[2])
        if av == 0 and bv == 0:
            out.append([0.0, 0.0, 0])
            continue
        if av > 0 and bv > 0:
            x, y = ax + t * (bx - ax), ay + t * (by - ay)
        elif av > 0:
            x, y = ax, ay
        else:
            x, y = bx, by
        out.append([x, y, av if av > 0 else bv])
    return out


def interpolate(keyframes: Keyframes) -> Tracks:
    """Linear shapes for every frame strictly between two consecutive keyframes.

    Boxes blend their rectangle; keypoints blend each joint on its own. A
    joint hidden in both keyframes stays hidden, and occlusion follows the
    earlier keyframe. Nothing before the first keyframe or after the last:
    there is no second end to interpolate towards, and holding a shape still
    would be a guess.
    """
    keys = sorted(keyframes)
    out: Tracks = {}
    for start, end in zip(keys, keys[1:]):
        a, b = keyframes[start], keyframes[end]
        pairs = match(a, b)
        for n in range(start + 1, end):
            t = (n - start) / (end - start)
            made: list[Annotation] = []
            for i, j in pairs:
                first, second = a[i], b[j]
                if first.kind is AnnotationKind.KEYPOINTS and second.kind is AnnotationKind.KEYPOINTS:
                    made.append(
                        _kp_annotation(
                            first.label,
                            _interpolate_points(_kp_points(first), _kp_points(second), t),
                            track_id=first.track_id,
                            attributes=first.attributes,
                        )
                    )
                else:
                    if first.box is None or second.box is None:
                        continue
                    made.append(
                        _tracked(
                            first.label,
                            lerp(first.box, second.box, t),
                            track_id=first.track_id,
                            attributes=first.attributes,
                        )
                    )
            out[n] = made
    return out


def _clamped(values: Sequence[float], width: int, height: int) -> BBox | None:
    """A tracker's box pulled back into the frame; ``None`` when it collapsed."""
    x, y, w, h = (float(v) for v in values)
    if w <= 0 or h <= 0:
        return None
    return BBox(x, y, w, h).clamped(width, height)


# ---------------------------------------------------------------- reading


def _capture(path: str, first: int) -> cv2.VideoCapture:
    """The video opened and positioned on frame ``first``."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise NotFound("Failed to open video", path=path)
    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    return cap


def _step(handle: JobHandle | None, n: int, first: int, last: int) -> None:
    """Report progress for frame ``n`` and stop if the job was cancelled."""
    if handle is None:
        return
    handle.raise_if_cancelled()
    handle.progress(
        100 * (n - first) / max(1, last - first),
        f"frame {n} of {last}",
        done=n - first,
        total=last - first,
        items="frames",
    )


# ---------------------------------------------------------------- OpenCV


@dataclass(slots=True)
class _Followed:
    """One object an OpenCV tracker follows from a keyframe: its box per frame."""

    label: str
    tracker: CvTracker
    boxes: dict[int, BBox]
    track_id: int | None = None
    attributes: str | None = None


def _emit(
    label: str,
    boxes: Mapping[int, BBox],
    skip: set[int],
    out: Tracks,
    *,
    track_id: int | None = None,
    attributes: str | None = None,
) -> None:
    """Every frame from the first box to the last, bridging frames the tracker lost."""
    known = sorted(boxes)
    for n in range(known[0], known[-1] + 1):
        if n in skip:
            continue
        if n in boxes:
            box = boxes[n]
        else:
            at = bisect(known, n)
            a, b = known[at - 1], known[at]
            box = lerp(boxes[a], boxes[b], (n - a) / (b - a))
        out.setdefault(n, []).append(_tracked(label, box, track_id=track_id, attributes=attributes))


def _close_segment(
    followed: list[_Followed],
    start: Sequence[Annotation],
    landing: Sequence[Annotation] | None,
    end: int,
    out: Tracks,
) -> None:
    """Write one keyframe-to-keyframe segment, pulled onto the keyframe it reaches.

    The drift found on the landing keyframe is spread linearly from none at
    the segment's start to all of it at ``end``, so the track meets both of
    the person's boxes exactly instead of jumping at the second one.
    """
    targets = {i: landing[j].box for i, j in match(start, landing)} if landing is not None else {}
    for k, obj in enumerate(followed):
        boxes = obj.boxes
        first = min(boxes)
        target = targets.get(k)
        if target is not None:
            if end in boxes:
                drift = [t - b for t, b in zip(target.xywh, boxes[end].xywh)]
                span = end - first
                boxes = {
                    n: BBox(
                        box.x + drift[0] * (n - first) / span,
                        box.y + drift[1] * (n - first) / span,
                        max(1.0, box.width + drift[2] * (n - first) / span),
                        max(1.0, box.height + drift[3] * (n - first) / span),
                    )
                    for n, box in boxes.items()
                }
            boxes[end] = target
        _emit(
            obj.label,
            boxes,
            {first, end} if landing is not None else {first},
            out,
            track_id=obj.track_id,
            attributes=obj.attributes,
        )


def _trackable(annotation: Annotation) -> bool:
    box = annotation.box
    if box is None:
        return False
    if min(box.width, box.height) < MIN_TRACKED_SIDE:
        logger.warning(
            "Not tracking a %s box of %.0fx%.0f px: too small", annotation.label, box.width, box.height
        )
        return False
    return True


def track_opencv(
    path: str,
    keyframes: Keyframes,
    last: int,
    settings: TrackSettings,
    size: tuple[int, int],
    handle: JobHandle | None = None,
) -> Tracks:
    """Follow every keyframe box with an OpenCV tracker up to frame ``last``."""
    create = OPENCV_TRACKERS[settings.tracker_type]
    seeds = {n: [a for a in group if _trackable(a)] for n, group in keyframes.items()}
    keys = sorted(seeds) if settings.use_keyframes else [min(seeds)]
    first = keys[0]
    width, height = size
    out: Tracks = {}
    followed: list[_Followed] = []
    segment_start = first

    def follow(image: np.ndarray, annotation: Annotation, n: int) -> _Followed:
        tracker = create()
        tracker.init(image, tuple(round(v) for v in annotation.box.xywh))
        return _Followed(
            annotation.label,
            tracker,
            {n: annotation.box},
            track_id=annotation.track_id,
            attributes=annotation.attributes,
        )

    cap = _capture(path, first)
    try:
        for n in range(first, last + 1):
            _step(handle, n, first, last)
            read, image = cap.read()
            if not read:
                logger.warning("Video ended at frame %d of %s", n, path)
                break
            for obj in followed:
                found, xywh = obj.tracker.update(image)
                box = _clamped(xywh, width, height) if found else None
                if box is not None:
                    obj.boxes[n] = box
            if n in keys:
                if followed:
                    _close_segment(followed, seeds[segment_start], seeds[n], n, out)
                followed = [follow(image, a, n) for a in seeds[n]]
                segment_start = n
        _close_segment(followed, seeds[segment_start], None, last, out)
    finally:
        cap.release()
    return out


# ---------------------------------------------------------------- SAM 2.1


def _from_mask(
    mask: np.ndarray, label: str, output_type: OutputType, size: tuple[int, int]
) -> Annotation | None:
    """The largest region of one propagated mask, as a box or a polygon."""
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    if output_type == "mask":
        flat = cv2.approxPolyDP(contour, 0.001 * cv2.arcLength(contour, True), True).flatten().tolist()
        if len(flat) < 6:
            return None
        return Annotation(label, AnnotationKind.POLYGON, polygon=Polygon.from_flat(flat), confidence=1.0)
    box = _clamped(cv2.boundingRect(contour), *size)
    return _tracked(label, box) if box is not None else None


def _prompted(followed: list[Annotation], prompts: Sequence[Annotation]) -> list[int]:
    """The object each keyframe box prompts, by index into ``followed``.

    A box goes to the object it matches (same label, nearest centre); any
    other box starts a new object.  ``followed`` is updated in place.
    """
    paired = {j: i for i, j in match(followed, prompts)}
    indices = []
    for j, prompt in enumerate(prompts):
        i = paired.get(j)
        if i is None:
            i = len(followed)
            followed.append(prompt)
        else:
            followed[i] = prompt
        indices.append(i)
    return indices


def track_sam2(
    path: str,
    keyframes: Keyframes,
    last: int,
    settings: TrackSettings,
    size: tuple[int, int],
    handle: JobHandle | None = None,
) -> Tracks:
    """Follow every keyframe's objects with SAM 2.1, one frame at a time.

    The session is fresh per run and starts on the earliest keyframe.  Every
    keyframe's boxes are prompts on their frame: a box on an object already
    followed corrects it there, any other box starts a new object.
    """
    import torch
    from transformers import Sam2VideoModel, Sam2VideoProcessor

    from visiofirm.inference.device import DevicePolicy
    from visiofirm.inference.hub import pretrained, sam2_checkpoint

    first = min(keyframes)
    if handle is not None:
        handle.progress(0, "loading SAM 2.1")
    policy = DevicePolicy.resolve(settings.device)
    checkpoint = sam2_checkpoint(settings.sam_model)
    processor: Sam2VideoProcessor = pretrained(Sam2VideoProcessor, checkpoint)
    model: Sam2VideoModel = pretrained(Sam2VideoModel, checkpoint).to(policy.torch_device).eval()
    session = processor.init_video_session(
        inference_device=policy.torch_device, video_storage_device="cpu", dtype=torch.float32
    )
    # Each object's box where it was last seen; its SAM object id is its index + 1.
    followed: list[Annotation] = []
    out: Tracks = {}
    cap = _capture(path, first)
    try:
        with torch.no_grad():
            for n in range(first, last + 1):
                _step(handle, n, first, last)
                read, image = cap.read()
                if not read:
                    logger.warning("Video ended at frame %d of %s", n, path)
                    break
                inputs = processor(
                    images=cv2.cvtColor(image, cv2.COLOR_BGR2RGB),
                    device=policy.torch_device,
                    return_tensors="pt",
                )
                prompts = [a for a in keyframes.get(n, ()) if a.box is not None]
                if prompts:
                    # All of a frame's boxes in one call: the processor replaces the set of
                    # newly prompted objects rather than adding to it, so with one call per
                    # box every object but the last lost its prompt and SAM failed.
                    processor.add_inputs_to_inference_session(
                        inference_session=session,
                        frame_idx=n - first,
                        obj_ids=[i + 1 for i in _prompted(followed, prompts)],
                        input_boxes=[[list(p.box.xyxy) for p in prompts]],
                        original_size=inputs["original_sizes"][0],
                    )
                output = model(inference_session=session, frame=inputs["pixel_values"][0])
                if prompts:
                    continue
                masks = processor.post_process_masks(
                    [output.pred_masks], original_sizes=inputs["original_sizes"], binarize=True
                )[0]
                for k, obj in enumerate(followed):
                    mask = masks[k, 0].cpu().numpy().astype(np.uint8)
                    found = _from_mask(mask, obj.label, settings.output_type, size)
                    if found is not None:
                        found = replace(found, track_id=obj.track_id, attributes=obj.attributes)
                        out.setdefault(n, []).append(found)
                        followed[k] = replace(
                            _tracked(obj.label, found.bounds),
                            track_id=obj.track_id,
                            attributes=obj.attributes,
                        )
    finally:
        cap.release()
        policy.release()
    return out


# ------------------------------------------------------------------ optical flow


@dataclass(slots=True)
class _FlowSegment:
    """One keyframe-to-keyframe segment followed point by point with optical flow."""

    annotation: Annotation
    start: int
    end: int | None
    landing: Annotation | None
    start_points: list[list[float]]
    visible: list[int]
    tracked: list[list[float]]
    history: dict[int, list[list[float]]]


def _flow_start(
    keys: Sequence[int],
    keyframes: Keyframes,
    index: int,
    paired: Mapping[int, Mapping[int, int]],
) -> list[_FlowSegment]:
    start = keys[index]
    end = keys[index + 1] if index + 1 < len(keys) else None
    annotations = list(keyframes[start])
    landing_list = list(keyframes[end]) if end is not None else []
    mapping = paired.get(index, {})
    segments: list[_FlowSegment] = []
    for i, annotation in enumerate(annotations):
        landing = landing_list[mapping[i]] if i in mapping else None
        points = _kp_points(annotation)
        visible = [idx for idx, point in enumerate(points) if int(point[2]) > 0]
        tracked = [[float(points[idx][0]), float(points[idx][1])] for idx in visible]
        segments.append(
            _FlowSegment(
                annotation=annotation,
                start=start,
                end=end,
                landing=landing,
                start_points=points,
                visible=visible,
                tracked=tracked,
                history={},
            )
        )
    return segments


def _flow_advance(
    previous: np.ndarray,
    current: np.ndarray,
    segments: Sequence[_FlowSegment],
    frame: int,
    size: tuple[int, int],
) -> None:
    width, height = size
    owners: list[tuple[_FlowSegment, int]] = []
    points: list[list[float]] = []
    for segment in segments:
        for position, _index in enumerate(segment.visible):
            owners.append((segment, position))
            points.append(segment.tracked[position])
    if points:
        source = np.array(points, dtype=np.float32).reshape(-1, 1, 2)
        found, status, _err = cv2.calcOpticalFlowPyrLK(
            previous,
            current,
            source,
            None,
            winSize=(21, 21),
            maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01),
        )
        if found is not None and status is not None:
            for (segment, position), (nx, ny), ok in zip(
                owners, found.reshape(-1, 2), status.reshape(-1), strict=True
            ):
                if (
                    ok
                    and np.isfinite(nx)
                    and np.isfinite(ny)
                    and 0 <= nx <= width - 1
                    and 0 <= ny <= height - 1
                ):
                    segment.tracked[position] = [float(nx), float(ny)]
    for segment in segments:
        segment.history[frame] = [list(xy) for xy in segment.tracked]


def _flow_close(segments: Sequence[_FlowSegment], end: int | None, last: int, out: Tracks) -> None:
    for segment in segments:
        landing_points = _kp_points(segment.landing) if segment.landing is not None else None
        count = max(len(segment.start_points), len(landing_points or ()))
        visible_at = {index: position for position, index in enumerate(segment.visible)}
        drift: list[list[float] | None] = [None] * len(segment.visible)
        if segment.landing is not None and end is not None and end != segment.start:
            tracked_end = segment.history.get(end, segment.tracked)
            for position, index in enumerate(segment.visible):
                if (
                    landing_points is not None
                    and index < len(landing_points)
                    and int(landing_points[index][2]) > 0
                ):
                    lx, ly = float(landing_points[index][0]), float(landing_points[index][1])
                    tx, ty = tracked_end[position]
                    drift[position] = [lx - tx, ly - ty]
        frames = range(segment.start + 1, end if end is not None else last + 1)
        for frame in frames:
            current = segment.history.get(frame, segment.tracked)
            points: list[list[float]] = []
            for index in range(count):
                a = segment.start_points[index] if index < len(segment.start_points) else [0.0, 0.0, 0]
                av = int(a[2])
                lv = (
                    int(landing_points[index][2])
                    if landing_points is not None and index < len(landing_points)
                    else 0
                )
                if av == 0 and lv == 0:
                    points.append([0.0, 0.0, 0])
                    continue
                if av == 0:
                    landing_point = landing_points[index]  # type: ignore[index]
                    points.append([float(landing_point[0]), float(landing_point[1]), lv])
                    continue
                position = visible_at[index]
                x, y = current[position]
                wanted = drift[position]
                if wanted is not None and end is not None and end != segment.start:
                    t = (frame - segment.start) / (end - segment.start)
                    x += wanted[0] * t
                    y += wanted[1] * t
                points.append([x, y, av])
            if any(int(point[2]) > 0 for point in points):
                out.setdefault(frame, []).append(
                    _kp_annotation(
                        segment.annotation.label,
                        points,
                        track_id=segment.annotation.track_id,
                        attributes=segment.annotation.attributes,
                    )
                )


def track_flow(
    path: str,
    keyframes: Keyframes,
    last: int,
    settings: TrackSettings,
    size: tuple[int, int],
    handle: JobHandle | None = None,
) -> Tracks:
    """Follow every keyframe's joints with pyramidal Lucas-Kanade optical flow.

    Each keyframe-to-keyframe segment is flowed forward; the drift found on
    the landing keyframe is spread back linearly, as the OpenCV box tracker
    does with ``use_keyframes``. A segment after the last keyframe runs to
    ``last`` without a landing.
    """
    keys = sorted(frame for frame in keyframes if 0 <= frame <= last)
    if not keys:
        raise ValidationFailed("Tracking needs at least one keyframe")
    for frame in keys:
        for annotation in keyframes[frame]:
            if annotation.kind is not AnnotationKind.KEYPOINTS:
                raise ValidationFailed(
                    "Optical flow tracks keypoints only", frame=frame, label=annotation.label
                )
    paired: dict[int, dict[int, int]] = {}
    for index in range(len(keys) - 1):
        first = list(keyframes[keys[index]])
        second = list(keyframes[keys[index + 1]])
        paired[index] = {i: j for i, j in match(first, second)}
    out: Tracks = {}
    first = keys[0]
    key_set = set(keys)
    active: list[_FlowSegment] = []
    cap = _capture(path, first)
    previous: np.ndarray | None = None
    last_read = first - 1
    try:
        for frame in range(first, last + 1):
            _step(handle, frame, first, last)
            read, image = cap.read()
            if not read:
                logger.warning("Video ended at frame %d of %s", frame, path)
                break
            last_read = frame
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            if previous is not None and active:
                _flow_advance(previous, gray, active, frame, size)
            if frame in key_set:
                if active:
                    _flow_close(active, frame, last_read, out)
                    active = []
                active = _flow_start(keys, keyframes, keys.index(frame), paired)
            previous = gray
        if active and last_read >= first:
            _flow_close(active, None, last_read, out)
    finally:
        cap.release()
    return out


# ------------------------------------------------------------------------- pose


@dataclass(slots=True)
class _PoseTrack:
    track_id: int
    keyframes: dict[int, Annotation]
    reference: Annotation
    attributes: str | None
    first_frame: int


def _pose_detection(
    label: str, box: BBox | None, points: Sequence[Sequence[float]], confidence: float
) -> Annotation:
    triples = [[float(p[0]), float(p[1]), int(p[2])] for p in points]
    geometry = json.dumps({"points": triples}, separators=(",", ":"))
    if box is None:
        from visiofirm.annotypes.keypoints import _bbox_of

        box = _bbox_of([(p[0], p[1], p[2]) for p in triples])
    return Annotation(
        label=label, kind=AnnotationKind.KEYPOINTS, box=box, geometry=geometry, confidence=confidence
    )


def associate_poses(
    tracks: Mapping[int, Annotation], detections: Sequence[Annotation], threshold: float = 0.2
) -> list[tuple[int, Annotation]]:
    """Pair pose detections to tracks by OKS, highest overlap first, one to one."""
    from visiofirm.annotypes.keypoints import oks

    scored: list[tuple[float, int, int]] = []
    for track_id, reference in tracks.items():
        for index, detection in enumerate(detections):
            if detection.label != reference.label:
                continue
            score = oks(reference, detection)
            if score >= threshold:
                scored.append((score, track_id, index))
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    used_tracks: set[int] = set()
    used_detections: set[int] = set()
    pairs: list[tuple[int, Annotation]] = []
    for _score, track_id, index in scored:
        if track_id in used_tracks or index in used_detections:
            continue
        used_tracks.add(track_id)
        used_detections.add(index)
        pairs.append((track_id, detections[index]))
    return pairs


def _model_detections(
    result: Any,
    labels: set[str],
    single_label: str | None,
    model_names: Mapping[int, str] | None,
) -> list[Annotation]:
    keypoints = getattr(result, "keypoints", None)
    if keypoints is None or getattr(keypoints, "data", None) is None:
        return []
    data = keypoints.data.cpu().numpy()
    boxes = getattr(result, "boxes", None)
    xyxy = boxes.xyxy.cpu().numpy() if boxes is not None and boxes.xyxy is not None else None
    classes = boxes.cls.cpu().numpy() if boxes is not None and boxes.cls is not None else None
    confidences = boxes.conf.cpu().numpy() if boxes is not None and boxes.conf is not None else None
    names = model_names or getattr(result, "names", None) or getattr(keypoints, "names", None) or {}
    found: list[Annotation] = []
    for index in range(len(data)):
        model_label = None
        if classes is not None and names is not None:
            try:
                model_label = str(names[int(classes[index])])
            except (KeyError, IndexError, TypeError, ValueError):
                model_label = None
        label = model_label if model_label in labels else single_label
        if label is None:
            continue
        points: list[list[float]] = []
        for row in data[index]:
            values = [float(v) for v in row]
            confidence = values[2] if len(values) >= 3 else 1.0
            visibility = 2 if confidence >= 0.5 else 1 if confidence >= 0.2 else 0
            points.append([values[0], values[1], visibility])
        if not any(point[2] > 0 for point in points):
            continue
        box = None
        if xyxy is not None and index < len(xyxy):
            try:
                box = BBox.from_xyxy(*(float(v) for v in xyxy[index][:4]))
            except ValidationFailed:
                box = None
        score = float(confidences[index]) if confidences is not None and index < len(confidences) else 1.0
        found.append(_pose_detection(label, box, points, score))
    return found


def track_pose(
    path: str,
    keyframes: Keyframes,
    last: int,
    settings: TrackSettings,
    size: tuple[int, int],
    handle: JobHandle | None = None,
) -> Tracks:
    """Run a YOLO-pose model on every frame and pair detections to tracks by OKS."""
    from visiofirm.errors import InferenceFailed
    from visiofirm.inference.registry import ULTRALYTICS_HINT, ultralytics_installed

    if not ultralytics_installed():
        raise InferenceFailed("Pose tracking needs the Ultralytics extra", hint=ULTRALYTICS_HINT)
    from ultralytics import YOLO

    from visiofirm.utils.downloader import get_or_download_model

    keys = sorted(frame for frame in keyframes if 0 <= frame <= last)
    if not keys:
        raise ValidationFailed("Tracking needs at least one keyframe")
    labels = {a.label for group in keyframes.values() for a in group}
    single_label = next(iter(labels)) if len(labels) == 1 else None
    states: dict[int, _PoseTrack] = {}
    for frame in keys:
        for annotation in keyframes[frame]:
            if annotation.kind is not AnnotationKind.KEYPOINTS:
                raise ValidationFailed(
                    "Pose tracking tracks keypoints only", frame=frame, label=annotation.label
                )
            if annotation.track_id is None:
                raise ValidationFailed("Pose tracking needs tracks on its keyframes", frame=frame)
            if annotation.track_id not in states:
                states[annotation.track_id] = _PoseTrack(
                    track_id=annotation.track_id,
                    keyframes={},
                    reference=annotation,
                    attributes=annotation.attributes,
                    first_frame=frame,
                )
            states[annotation.track_id].keyframes[frame] = annotation
    model = YOLO(get_or_download_model(settings.pose_model))
    kwargs: dict[str, Any] = {}
    if settings.device not in ("auto",):
        kwargs["device"] = 0 if settings.device == "cuda" else settings.device
    out: Tracks = {}
    first = keys[0]
    cap = _capture(path, first)
    try:
        for frame in range(first, last + 1):
            _step(handle, frame, first, last)
            read, image = cap.read()
            if not read:
                logger.warning("Video ended at frame %d of %s", frame, path)
                break
            for state in states.values():
                if frame in state.keyframes:
                    state.reference = state.keyframes[frame]
                    state.attributes = state.reference.attributes
            active = {
                state.track_id: state.reference
                for state in states.values()
                if state.first_frame <= frame and frame not in state.keyframes
            }
            if not active:
                continue
            results = model(image, verbose=False, **kwargs)
            result = results[0] if results else None
            if result is None:
                continue
            names = getattr(result, "names", None) or getattr(model, "names", None)
            detections = _model_detections(result, labels, single_label, names)
            for track_id, detection in associate_poses(active, detections):
                state = states[track_id]
                state.reference = detection
                out.setdefault(frame, []).append(
                    replace(detection, confidence=1.0, track_id=track_id, attributes=state.attributes)
                )
    finally:
        cap.release()
    return out


# ---------------------------------------------------------------- running


@dataclass(frozen=True, slots=True)
class TrackOutcome:
    """What a run produced: frames that got boxes, and predictions written."""

    frames: int
    stored: int


def store(
    repo: ProjectRepository,
    video_id: int,
    tracks: Tracks,
    origin: str,
    span: tuple[int, int],
    labels: set[str],
    *,
    run_id: str | None = None,
) -> int:
    """Replace the tracked labels' predictions over ``span``, leaving human annotations alone.

    The whole span, not just the frames tracked this time: a proposal an
    earlier run left where this one lost the object would mix two runs.
    """
    human = {f.frame_number for f in repo.annotated_frames(video_id)}
    repo.delete_annotations(
        video_id=video_id, frame_range=span, labels=labels, predictions=True, unmark_reviewed=False
    )
    return sum(
        repo.add_predictions(repo.frame_image_id(video_id, n), tracks[n], origin=origin, run_id=run_id)
        for n in sorted(tracks)
        if n not in human
    )


def run_tracking(
    repo: ProjectRepository,
    video: VideoRecord,
    keyframes: Keyframes,
    end_frame: int,
    settings: TrackSettings,
    handle: JobHandle | None = None,
) -> TrackOutcome:
    """Track from the keyframes up to ``end_frame`` and store the result."""
    if not keyframes:
        raise ValidationFailed("Tracking needs at least one keyframe")
    if settings.kind == "keypoints":
        if settings.method not in ("interpolate", "flow", "pose"):
            raise ValidationFailed("Keypoints track with interpolate, flow or pose", method=settings.method)
    elif settings.method in ("flow", "pose"):
        raise ValidationFailed("flow and pose track keypoints, not shapes", method=settings.method)
    last = min(end_frame, video.frame_count - 1)
    keyframes = {n: list(group) for n, group in keyframes.items() if 0 <= n <= last}
    if not keyframes:
        raise ValidationFailed("No keyframe lies in the range", end_frame=end_frame)
    if settings.method == "interpolate" and len(keyframes) < 2:
        raise ValidationFailed("Interpolation needs at least two keyframes", keyframes=len(keyframes))
    if settings.kind == "keypoints":
        for frame, group in keyframes.items():
            for annotation in group:
                if annotation.kind is not AnnotationKind.KEYPOINTS:
                    raise ValidationFailed(
                        "Keypoints track keypoints only", frame=frame, label=annotation.label
                    )
        if settings.method == "pose":
            from visiofirm.errors import InferenceFailed
            from visiofirm.inference.registry import ULTRALYTICS_HINT, ultralytics_installed

            if not ultralytics_installed():
                raise InferenceFailed("Pose tracking needs the Ultralytics extra", hint=ULTRALYTICS_HINT)
    from visiofirm.actor import current as current_actor
    from visiofirm.services.video_tracks import ensure_keyframe_tracks, prepare_frame_annotations

    keyframes = ensure_keyframe_tracks(repo, video, keyframes, created_by=current_actor().user_id)
    keyframes = {frame: prepare_frame_annotations(repo, video, group) for frame, group in keyframes.items()}
    size = (video.width, video.height)
    if settings.method == "interpolate":
        tracks = interpolate(keyframes)
    elif settings.method == "cv2":
        tracks = track_opencv(video.path, keyframes, last, settings, size, handle)
    elif settings.method == "flow":
        tracks = track_flow(video.path, keyframes, last, settings, size, handle)
    elif settings.method == "pose":
        tracks = track_pose(video.path, keyframes, last, settings, size, handle)
    else:
        tracks = track_sam2(video.path, keyframes, last, settings, size, handle)
    span = (min(keyframes), max(keyframes) if settings.method == "interpolate" else last)
    labels = {a.label for group in keyframes.values() for a in group}
    from dataclasses import asdict

    from visiofirm.services import runs

    model = {
        "pose": settings.pose_model,
        "sam2": settings.sam_model,
        "cv2": settings.tracker_type,
    }.get(settings.method, settings.method)
    run = runs.create_run(
        repo,
        kind="track",
        model=model,
        parameters={
            **asdict(settings),
            "video_id": video.video_id,
            "start_frame": span[0],
            "end_frame": span[1],
            "labels": sorted(labels),
        },
        origin=settings.origin,
        task_id=repo.task.task_id,
        user_id=current_actor().user_id,
    )
    stored = store(repo, video.video_id, tracks, settings.origin, span, labels, run_id=run.id)
    logger.info(
        "Tracked %d frames of %s with %s; stored %d", len(tracks), video.name, settings.origin, stored
    )
    return TrackOutcome(frames=len(tracks), stored=stored)
