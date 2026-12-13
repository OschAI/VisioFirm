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
import logging
from bisect import bisect
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

import cv2
import numpy as np

from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, VideoRecord
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.inference.hub import SAM2_CHOICES, SAM2_MODELS

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services.jobs import JobHandle

logger = logging.getLogger(__name__)

TrackMethod = Literal["cv2", "interpolate", "sam2"]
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
    """The methods this host can run: SAM 2.1 needs the inference extra."""
    sam = all(importlib.util.find_spec(name) is not None for name in ("torch", "transformers"))
    return ["interpolate", *(["cv2"] if OPENCV_TRACKERS else []), *(["sam2"] if sam else [])]


@dataclass(frozen=True, slots=True)
class TrackSettings:
    """How to track: the method and the options that apply to it."""

    method: TrackMethod = "cv2"
    tracker_type: str = "csrt"
    use_keyframes: bool = False
    output_type: OutputType = "bbox"
    sam_model: str = SAM2_MODELS[0]
    device: str = "auto"

    def __post_init__(self) -> None:
        # Any other name would make the worker fetch or load an arbitrary model.
        if self.sam_model not in SAM2_CHOICES:
            raise ValidationFailed(
                "Unknown SAM 2 checkpoint", sam_model=self.sam_model, options=list(SAM2_MODELS)
            )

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


def _tracked(label: str, box: BBox) -> Annotation:
    return Annotation(label=label, kind=AnnotationKind.RECT, box=box, confidence=1.0)


def interpolate(keyframes: Keyframes) -> Tracks:
    """Linear boxes for every frame strictly between two consecutive keyframes.

    Nothing before the first keyframe or after the last: there is no second
    end to interpolate towards, and holding a box still would be a guess.
    """
    keys = sorted(keyframes)
    out: Tracks = {}
    for start, end in zip(keys, keys[1:]):
        a, b = keyframes[start], keyframes[end]
        pairs = match(a, b)
        for n in range(start + 1, end):
            t = (n - start) / (end - start)
            out[n] = [_tracked(a[i].label, lerp(a[i].box, b[j].box, t)) for i, j in pairs]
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
    handle.progress(100 * (n - first) / max(1, last - first), f"frame {n} of {last}")


# ---------------------------------------------------------------- OpenCV


@dataclass(slots=True)
class _Followed:
    """One object an OpenCV tracker follows from a keyframe: its box per frame."""

    label: str
    tracker: CvTracker
    boxes: dict[int, BBox]


def _emit(label: str, boxes: Mapping[int, BBox], skip: set[int], out: Tracks) -> None:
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
        out.setdefault(n, []).append(_tracked(label, box))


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
        _emit(obj.label, boxes, {first, end} if landing is not None else {first}, out)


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
        return _Followed(annotation.label, tracker, {n: annotation.box})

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
                        out.setdefault(n, []).append(found)
                        followed[k] = _tracked(obj.label, found.bounds)
    finally:
        cap.release()
        policy.release()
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
        repo.add_predictions(repo.frame_image_id(video_id, n), tracks[n], origin=origin)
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
    last = min(end_frame, video.frame_count - 1)
    size = (video.width, video.height)
    if settings.method == "interpolate":
        if len(keyframes) < 2:
            raise ValidationFailed("Interpolation needs at least two keyframes", keyframes=len(keyframes))
        tracks = interpolate(keyframes)
    elif settings.method == "cv2":
        tracks = track_opencv(video.path, keyframes, last, settings, size, handle)
    else:
        tracks = track_sam2(video.path, keyframes, last, settings, size, handle)
    span = (min(keyframes), max(keyframes) if settings.method == "interpolate" else last)
    labels = {a.label for group in keyframes.values() for a in group}
    stored = store(repo, video.video_id, tracks, settings.origin, span, labels)
    logger.info(
        "Tracked %d frames of %s with %s; stored %d", len(tracks), video.name, settings.origin, stored
    )
    return TrackOutcome(frames=len(tracks), stored=stored)
