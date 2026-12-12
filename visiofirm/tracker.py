# visiofirm/tracker.py
"""Object tracking across the frames of a video.

Three strategies share one base class: an OpenCV tracker, pure keyframe
interpolation, and SAM2 mask propagation.  All of them produce
:class:`~visiofirm.domain.Annotation` objects keyed by frame number, which
:meth:`VFTrackerBase.push_to_db` stores as model proposals.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any, NoReturn

import cv2
import numpy as np
from ultralytics.models.sam import SAM, SAM2VideoPredictor

from visiofirm.config import TMP_FOLDER
from visiofirm.domain import Annotation, AnnotationKind, BBox, FrameRecord, Polygon
from visiofirm.errors import Conflict, InferenceFailed, NotFound, ValidationFailed, VisioFirmError
from visiofirm.utils.downloader import get_or_download_model

logger = logging.getLogger(__name__)


def ultralytics_masks(result: object) -> np.ndarray | None:
    """Masks of one ultralytics result as an ``(N, H, W)`` array, or ``None``.

    The SAM wrappers are the one dependency here whose return shape moves
    between releases: ``masks.data`` is a torch tensor in some versions and an
    array-like in others, a single image may come back wrapped in a list, and a
    frame with nothing detected carries no ``masks`` at all.  Keeping the
    probing in one place is what stops that spreading through the trackers.
    """
    if result is None:
        return None
    if isinstance(result, (list, tuple)):
        return ultralytics_masks(result[0]) if result else None
    try:
        masks = getattr(result, "masks", None)
        if masks is None:
            return None
        data = getattr(masks, "data", masks)
        to_cpu = getattr(data, "cpu", None)
        if to_cpu is not None:
            data = to_cpu()
        array = np.asarray(data)
    except Exception as exc:  # noqa: BLE001 - a shape we do not know is a missing mask
        logger.warning(f"Failed to parse SAM result masks: {exc}")
        return None
    return array if array.ndim == 3 and array.shape[0] else None


def first_mask(result: object) -> np.ndarray | None:
    """Single binary ``(H, W)`` mask from a SAM result, 0/1 valued."""
    masks = ultralytics_masks(result)
    return (masks[0] > 0).astype(np.uint8) if masks is not None else None


class VFTrackerBase:
    """
    Base class for trackers.
    """

    def __init__(
        self, project, video_path, start_frame, end_frame, initial_annotations, frame_step=1, device="cpu"
    ):
        self.project = project
        self.video_path = video_path
        self.start_frame = int(start_frame)  # Ensure int
        self.end_frame = int(end_frame)
        self.initial_annotations = initial_annotations
        self.frame_step = frame_step
        self.device = device
        self.status = "not_started"
        self.progress = 0
        self.results: dict[int, list[Annotation]] = {}
        self.thread: threading.Thread | None = None
        self.cap = None
        self.fps = None
        self.video_h = None
        self.video_w = None
        self.video_id = None
        self.frame_data: list[FrameRecord] = []

    def _fail(self, detail: str, exc: BaseException) -> NoReturn:
        """Mark the run failed and re-raise, keeping the traceback and status.

        A typed failure already carries the status the client should see, so it
        travels unchanged; anything else is a decode or model fault and reaches
        the API as a 500 rather than vanishing into a single log line.
        """
        logger.exception("%s for %s", detail, self.video_path)
        self.status = "failed"
        self.progress = 0
        if isinstance(exc, VisioFirmError):
            raise exc
        raise InferenceFailed(detail, video=self.video_path) from exc

    def _clamped_box(self, values: Sequence[float]) -> BBox | None:
        """Pull a tracked box back inside the frame, or ``None`` when degenerate.

        A tracker that has lost its target reports a zero-extent box, which
        :class:`BBox` rejects outright.
        """
        x, y, w, h = (float(v) for v in values)
        if w <= 0 or h <= 0:
            return None
        box = BBox(x, y, w, h)
        if not self.video_w or not self.video_h:
            # Pure interpolation never opens the video, so the frame size is
            # only known when the database recorded it.
            return box
        return box.clamped(self.video_w, self.video_h)

    def _interpolate_box(self, first: BBox, second: BBox, factor: float) -> BBox | None:
        """Linear blend of two boxes, pulled back inside the frame."""
        return self._clamped_box([a + factor * (b - a) for a, b in zip(first.xywh, second.xywh)])

    def _seed_annotation(self, seed: Mapping[str, Any]) -> Annotation | None:
        """Convert one caller-supplied seed into a tracked annotation."""
        box = self._clamped_box(seed["bbox"]) if seed.get("bbox") else None
        if box is None:
            logger.warning(f"Skipping seed annotation without a usable box: {seed}")
            return None
        return Annotation(
            label=seed.get("label", "object"), kind=AnnotationKind.RECT, box=box, confidence=1.0
        )

    def _group_seeds_by_frame(self, *, drop_distant: bool) -> dict[int, list[Annotation]]:
        """Group the seeds by the in-range frame nearest each ``keyframe_frame``.

        The frame a client names need not be one the selection covers.  A
        tracker can still re-initialise from a seed that landed a few frames
        off, whereas interpolation would stretch it across the wrong span, so
        ``drop_distant`` says which of the two is being served.
        """
        grouped: dict[int, list[Annotation]] = {}
        if not self.frame_data:
            return grouped
        ordered = sorted(self.initial_annotations, key=lambda a: a.get("keyframe_frame", self.start_frame))
        for seed in ordered:
            wanted = int(seed.get("keyframe_frame", self.start_frame))
            nearest = min(self.frame_data, key=lambda f: abs(f.frame_number - wanted)).frame_number
            if abs(nearest - wanted) > 1:
                logger.warning(f"No close match for keyframe_frame {wanted}, using {nearest}")
                if drop_distant:
                    continue
            annotation = self._seed_annotation(seed)
            if annotation is not None:
                grouped.setdefault(nearest, []).append(annotation)
        return grouped

    def average_multiples_of_30(self):
        multiples = [fn for fn in list(self.results.keys()) if fn % 30 == 0]
        for fn in multiples:
            prev_fns = [f for f in self.results if f < fn]
            next_fns = [f for f in self.results if f > fn]
            if not prev_fns and not next_fns:
                continue
            if not prev_fns:
                # first, copy next
                self.results[fn] = list(self.results[min(next_fns)])
                continue
            if not next_fns:
                # last, copy prev
                self.results[fn] = list(self.results[max(prev_fns)])
                continue
            # average
            prev_annos = self.results[max(prev_fns)]
            next_annos = self.results[min(next_fns)]
            if len(prev_annos) != len(next_annos):
                logger.warning(
                    f"Annotation count mismatch {len(prev_annos)} vs {len(next_annos)} at {fn}, skipping average"
                )
                continue
            # assume same order and labels
            avg_annos = []
            for p, n in zip(prev_annos, next_annos):
                if p.label != n.label:
                    logger.warning(f"Label mismatch at {fn}: {p.label} vs {n.label}, copying prev")
                    avg_annos.append(p)
                    continue
                confidence = ((p.confidence or 1.0) + (n.confidence or 1.0)) / 2
                if p.box is not None and n.box is not None:
                    box = BBox(*((a + b) / 2 for a, b in zip(p.box.xywh, n.box.xywh)))
                    avg_annos.append(replace(p, box=box, confidence=confidence))
                else:
                    # Polygon vertices do not correspond between frames, so there
                    # is nothing meaningful to average: the earlier shape stands.
                    avg_annos.append(p)
            self.results[fn] = avg_annos

    def _init_capture(self):
        self.cap = cv2.VideoCapture(self.video_path)
        if not self.cap.isOpened():
            raise NotFound("Failed to open video", path=self.video_path)
        self.fps = self.cap.get(cv2.CAP_PROP_FPS)
        self.video_h = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.video_w = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))

    def _get_frame_data(self):
        """Resolve the video and build the :class:`FrameRecord` list for the range.

        Reads through the repository.  The previous version also used its
        cursor after the enclosing ``with sqlite3.connect(...)`` block had
        exited, which only worked because that context manager ends the
        transaction without closing the connection.

        Frames the database has no row for are still tracked: they stand in
        with negative ids, and :meth:`push_to_db` resolves the real image id
        through ``frame_image_id`` when it writes.
        """
        from visiofirm.db.repository import ProjectRepository

        repo = ProjectRepository.of(self.project)
        video = next((v for v in repo.videos() if v.path == self.video_path), None)
        if video is None:
            raise NotFound("Video not found in database", path=self.video_path)

        self.video_id = video.video_id
        self.video_w = video.width or self.video_w
        self.video_h = video.height or self.video_h
        self.fps = video.fps or self.fps

        last = max(0, video.frame_count - 1)
        start_frame = max(0, min(self.start_frame, last))
        end_frame = max(start_frame, min(self.end_frame, last))

        known = {f.frame_number: f for f in repo.frames(self.video_id)}
        missing = sum(1 for n in range(start_frame, end_frame + 1) if n not in known)
        if missing:
            logger.warning(
                "Missing %d frame rows in range [%d, %d] for video %s",
                missing,
                start_frame,
                end_frame,
                self.video_id,
            )

        self.frame_data = [
            known[n]
            if n in known
            else FrameRecord(
                frame_id=-1,
                video_id=self.video_id,
                image_id=-1,
                frame_number=n,
                subsampled=False,
                timestamp=n / self.fps if self.fps else 0.0,
            )
            for n in range(start_frame, end_frame + 1)
        ]

    def run(self):
        """Synchronous run. Blocks until done."""
        if self.status == "running":
            raise Conflict("Tracking already running", video=self.video_path)
        self._run_core()
        return self.get_status()

    def run_threaded(self, callback: Callable[[dict], None] | None = None):
        """Background thread. Optional callback for status."""
        if self.status == "running":
            raise Conflict("Tracking already running", video=self.video_path)
        self.thread = threading.Thread(target=self._run_core)
        self.thread.start()
        if callback:

            def poll():
                while self.thread.is_alive():
                    callback(self.get_status())
                    time.sleep(1)
                callback(self.get_status())

            threading.Thread(target=poll).start()
        return self.thread

    def get_status(self) -> dict[str, Any]:
        """Status snapshot, with the tracked shapes in the UI's JSON shape."""
        results = None
        if self.status == "completed":
            results = {fn: [a.to_payload() for a in annos] for fn, annos in self.results.items()}
        return {"status": self.status, "progress": self.progress, "results": results}

    def _run_core(self):
        raise NotImplementedError("Subclasses must implement _run_core")

    def fill_missing_segments(self, results_dict: dict[int, list[Annotation]]) -> None:
        # Sort frame data by frame number
        sorted_frame_data = sorted(self.frame_data, key=lambda f: f.frame_number)
        # Get a list of all frame_nums that have annotations
        annotated_frame_nums = sorted(results_dict.keys())

        # There must be at least two annotated frames to perform interpolation
        if len(annotated_frame_nums) < 2:
            return

        # Identify segments that lack annotations
        segments = []
        start_of_segment = None
        end_of_segment = None

        # Iterate over sorted frame data to identify segments without annotations
        for record in sorted_frame_data:
            if record.frame_number not in results_dict:
                if start_of_segment is None:
                    start_of_segment = record.frame_number  # Start of a potential missing segment
                end_of_segment = record.frame_number  # Update the end of the potential missing segment
            else:
                if start_of_segment is not None:
                    segments.append((start_of_segment, end_of_segment))
                    start_of_segment = None
                    end_of_segment = None

        # Add the last segment if it ends without finding another annotation
        if start_of_segment is not None:
            segments.append((start_of_segment, end_of_segment))

        # Interpolate for each identified segment
        for segment_start, segment_end in segments:
            prev_fn = None
            next_fn = None
            prev_annos = None
            next_annos = None

            # Find the latest annotated frame_num before the segment starts
            for fn in reversed(annotated_frame_nums):
                if fn < segment_start:
                    prev_fn = fn
                    prev_annos = results_dict[prev_fn]
                    break

            # Find the earliest annotated frame_num after the segment ends
            for fn in annotated_frame_nums:
                if fn > segment_end:
                    next_fn = fn
                    next_annos = results_dict[next_fn]
                    break

            # If we have both surrounding annotated frames, interpolate
            if prev_fn is not None and next_fn is not None and prev_annos and next_annos:
                # Calculate the interpolation factor for each frame in the missing segment
                for record in sorted_frame_data:
                    if segment_start <= record.frame_number <= segment_end:
                        factor = (record.frame_number - prev_fn) / (next_fn - prev_fn)
                        interpolated_annos = []

                        # Interpolate each corresponding annotation
                        for prev_anno, next_anno in zip(prev_annos, next_annos):
                            if prev_anno.box is None or next_anno.box is None:
                                continue
                            box = self._interpolate_box(prev_anno.box, next_anno.box, factor)
                            if box is None:
                                continue
                            interpolated_annos.append(
                                Annotation(
                                    label=prev_anno.label,
                                    kind=AnnotationKind.RECT,
                                    box=box,
                                    confidence=((prev_anno.confidence or 1.0) + (next_anno.confidence or 1.0))
                                    / 2,
                                )
                            )

                        # Add interpolated annotations for this frame
                        results_dict[record.frame_number] = interpolated_annos

    def push_to_db(self) -> int:
        """Store tracked shapes as model proposals.

        Writes through the repository rather than raw SQL: the pre-1.4 table
        names are compatibility views now, and views are not writable.  Frames
        that already carry human annotations are left untouched.
        """
        if self.status != "completed":
            raise Conflict("Tracking must be completed before pushing to DB", status=self.status)

        from visiofirm.db.repository import ProjectRepository

        repo = ProjectRepository.of(self.project)
        annotated = {s.image_id for s in repo.image_statuses() if s.annotated}

        stored = 0
        for frame_num, annos in self.results.items():
            image_id = repo.frame_image_id(self.video_id, frame_num)
            if image_id in annotated:
                logger.info("Skipping frame %s: already annotated by a human", frame_num)
                continue

            repo.delete_annotations(image_id=image_id, predictions=True, unmark_reviewed=False)
            stored += repo.add_predictions(image_id, annos)

        logger.info(
            "Pushed %d tracked proposals across %d frames for %s",
            stored,
            len(self.results),
            self.project.name,
        )
        return stored


class CV2Tracker(VFTrackerBase):
    """
    OpenCV-based tracker with optional interpolation for multiple annotated frames.
    Supports multiple annotations for single and multiple classes.
    """

    OPENCV_TRACKERS = {
        "csrt": cv2.TrackerCSRT_create,
        "kcf": cv2.TrackerKCF_create,
        "mil": cv2.TrackerMIL_create,
        "boosting": cv2.legacy.TrackerBoosting_create,
        "medianflow": cv2.legacy.TrackerMedianFlow_create,
        "tld": cv2.legacy.TrackerTLD_create,
        "mosse": cv2.legacy.TrackerMOSSE_create,
    }

    def __init__(
        self,
        project,
        video_path,
        start_frame,
        end_frame,
        initial_annotations,
        tracker_type="csrt",
        use_keyframes=False,
        frame_step=1,
    ):
        super().__init__(project, video_path, start_frame, end_frame, initial_annotations, frame_step)
        if tracker_type not in self.OPENCV_TRACKERS:
            raise ValidationFailed(
                "Unsupported tracker", tracker_type=tracker_type, options=list(self.OPENCV_TRACKERS)
            )
        self.tracker_type = tracker_type
        self.use_keyframes = use_keyframes
        self.keyframe_map: dict[int, list[Annotation]] = {}

    def _new_tracker(self, frame, annotation: Annotation):
        """An OpenCV tracker primed on ``annotation``'s box in ``frame``."""
        tracker = self.OPENCV_TRACKERS[self.tracker_type]()
        tracker.init(frame, tuple(int(v) for v in annotation.box.xywh))
        return tracker

    def _corrected_by_keyframes(self, frame_number: int, annos: list[Annotation]) -> list[Annotation]:
        """Pull tracked boxes towards the keyframes bracketing this frame.

        The tracker drifts between keyframes; the user drew those boxes, so
        they win wherever both bracketing keyframes describe the same object.
        """
        keyframes_fn = sorted(self.keyframe_map)
        for i_k in range(len(keyframes_fn) - 1):
            start_fn, end_fn = keyframes_fn[i_k], keyframes_fn[i_k + 1]
            if not start_fn <= frame_number < end_fn:
                continue
            factor = (frame_number - start_fn) / (end_fn - start_fn)
            prev_annos = self.keyframe_map[start_fn]
            next_annos = self.keyframe_map[end_fn]
            corrected = []
            for j, anno in enumerate(annos):
                if j >= len(prev_annos) or j >= len(next_annos):
                    logger.warning(
                        f"Mismatched annotation count at fn {frame_number}, skipping interpolation"
                    )
                    corrected.append(anno)
                    continue
                box = self._interpolate_box(prev_annos[j].box, next_annos[j].box, factor)
                corrected.append(replace(anno, box=box) if box is not None else anno)
            return corrected
        return annos

    def _run_core(self):
        try:
            self.status = "running"
            self.progress = 0

            self._get_frame_data()
            if self.use_keyframes:
                self.keyframe_map = self._group_seeds_by_frame(drop_distant=False)
            self._init_capture()

            if not self.frame_data:
                raise ValidationFailed(
                    "No frames in range", start_frame=self.start_frame, end_frame=self.end_frame
                )

            first_frame_num = self.frame_data[0].frame_number
            # Seek once to first frame and read
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, first_frame_num)
            ret, frame = self.cap.read()
            if not ret:
                # Try a retry once
                logger.warning(f"Failed to read first frame {first_frame_num}, retrying...")
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, first_frame_num)
                ret, frame = self.cap.read()
            if not ret:
                raise InferenceFailed(
                    "Failed to read first frame", frame=first_frame_num, video=self.video_path
                )

            # Init trackers at first frame
            if self.use_keyframes:
                initials = self.keyframe_map.get(first_frame_num, [])
            else:
                initials = [a for a in map(self._seed_annotation, self.initial_annotations) if a]
            trackers = [(self._new_tracker(frame, anno), anno.label) for anno in initials]
            self.results[first_frame_num] = list(initials)

            num_frames = len(self.frame_data)
            # Track the "current" frame index we've consumed from frame_data
            current_idx = 0  # we've consumed index 0
            for idx in range(1, num_frames):
                record = self.frame_data[idx]

                # If contiguous, avoid seeking: read next frame
                if idx == current_idx + 1:
                    ret, frame = self.cap.read()
                else:
                    # Only seek when necessary (jumping)
                    self.cap.set(cv2.CAP_PROP_POS_FRAMES, record.frame_number)
                    ret, frame = self.cap.read()

                if not ret:
                    logger.warning(
                        f"Failed to read frame {record.frame_number} at idx {idx}; attempting one retry..."
                    )
                    # Retry once
                    self.cap.set(cv2.CAP_PROP_POS_FRAMES, record.frame_number)
                    ret, frame = self.cap.read()
                    if not ret:
                        logger.error(f"Retry failed for frame {record.frame_number}; breaking loop")
                        break

                # update current_idx to match the frame we just consumed
                current_idx = idx

                # If keyframe, reset trackers
                if self.use_keyframes and record.frame_number in self.keyframe_map:
                    trackers = [
                        (self._new_tracker(frame, anno), anno.label)
                        for anno in self.keyframe_map[record.frame_number]
                    ]

                # Update trackers
                frame_annos = []
                for tracker, label in trackers:
                    success, new_bbox = tracker.update(frame)
                    if not success:
                        logger.warning(f"Tracker lost for {label} at frame {record.frame_number}")
                        continue
                    box = self._clamped_box(new_bbox)
                    if box is None:
                        logger.warning(f"Degenerate box for {label} at frame {record.frame_number}")
                        continue
                    frame_annos.append(
                        Annotation(label=label, kind=AnnotationKind.RECT, box=box, confidence=1.0)
                    )

                if self.use_keyframes and frame_annos:
                    frame_annos = self._corrected_by_keyframes(record.frame_number, frame_annos)

                self.results[record.frame_number] = frame_annos
                self.progress = (idx + 1) / num_frames * 100

            self.fill_missing_segments(self.results)
            self.average_multiples_of_30()
            if self.cap:
                self.cap.release()
            self.status = "completed"
            logger.info(f"Tracking completed for {self.video_path}")
        except Exception as exc:  # noqa: BLE001 - re-raised typed by _fail
            if self.cap:
                self.cap.release()
            self._fail("Tracking failed", exc)


class VFInterpolator(VFTrackerBase):
    """
    Pure interpolation tracker between annotated start and end frames (or multiple keyframes).
    Supports multiple annotations for single and multiple classes.
    """

    def __init__(self, project, video_path, start_frame, end_frame, initial_annotations, frame_step=1):
        super().__init__(project, video_path, start_frame, end_frame, initial_annotations, frame_step)
        self.keyframe_map: dict[int, list[Annotation]] = {}

    def _run_core(self):
        try:
            self.status = "running"
            self.progress = 0

            self._get_frame_data()
            if not self.frame_data:
                raise ValidationFailed(
                    "No frames in range", start_frame=self.start_frame, end_frame=self.end_frame
                )
            self.keyframe_map = self._group_seeds_by_frame(drop_distant=True)
            if len(self.keyframe_map) < 2:
                raise ValidationFailed(
                    "For interpolation, at least 2 keyframes are required", keyframes=len(self.keyframe_map)
                )

            keyframes_fn = sorted(self.keyframe_map)
            num_objects = len(self.keyframe_map[keyframes_fn[0]])
            for fn in keyframes_fn:
                if len(self.keyframe_map[fn]) != num_objects:
                    raise ValidationFailed(
                        "All keyframes must have the same number of annotations",
                        frame=fn,
                        expected=num_objects,
                        given=len(self.keyframe_map[fn]),
                    )

            # No need for capture in pure interpolation
            num_frames = len(self.frame_data)
            for idx, record in enumerate(self.frame_data):
                # Find prev/next keyframe indices
                prev_idx = 0
                for i in range(1, len(keyframes_fn)):
                    if record.frame_number < keyframes_fn[i]:
                        prev_idx = i - 1
                        break
                else:
                    prev_idx = len(keyframes_fn) - 1
                prev_fn = keyframes_fn[prev_idx]
                next_fn = keyframes_fn[prev_idx + 1] if prev_idx + 1 < len(keyframes_fn) else keyframes_fn[-1]
                factor = 0 if prev_fn == next_fn else (record.frame_number - prev_fn) / (next_fn - prev_fn)
                frame_annos = []
                for j in range(num_objects):
                    prev_anno = self.keyframe_map[prev_fn][j]
                    next_anno = self.keyframe_map[next_fn][j]
                    box = self._interpolate_box(prev_anno.box, next_anno.box, factor)
                    if box is None:
                        continue
                    frame_annos.append(
                        Annotation(label=prev_anno.label, kind=AnnotationKind.RECT, box=box, confidence=1.0)
                    )
                self.results[record.frame_number] = frame_annos
                self.progress = (idx + 1) / num_frames * 100

            self.fill_missing_segments(self.results)
            self.average_multiples_of_30()
            self.status = "completed"
            logger.info(f"Interpolation completed for {self.video_path}")
        except Exception as exc:  # noqa: BLE001 - re-raised typed by _fail
            self._fail("Interpolation failed", exc)


def sample_pos_neg_from_mask(mask, n_pos=6, n_neg=12, neg_dilate=25):
    """
    mask: binary (H,W) uint8 or bool
    returns: points_list [[x,y],...], labels_list [1/0,...]
    Strategy:
      - sample up to n_pos points from mask interior (attempt spatial spread)
      - dilate mask by neg_dilate and take ring area as negative candidate; sample up to n_neg points
    """
    h, w = mask.shape
    ys, xs = np.where(mask > 0)
    pts = []
    lbls = []
    if len(xs) > 0:
        # attempt to evenly sample interior points
        if len(xs) <= n_pos:
            choose = np.arange(len(xs))
        else:
            choose = np.linspace(0, len(xs) - 1, n_pos).astype(int)
        for idx in choose:
            pts.append([int(xs[idx]), int(ys[idx])])
            lbls.append(1)
    # negative area: dilated minus mask
    kernel = np.ones((neg_dilate, neg_dilate), np.uint8)
    dilated = cv2.dilate((mask > 0).astype(np.uint8), kernel, iterations=1)
    ring = (dilated > 0) & (mask == 0)
    nys, nxs = np.where(ring)
    if len(nxs) > 0:
        if len(nxs) <= n_neg:
            choose = np.arange(len(nxs))
        else:
            choose = np.linspace(0, len(nxs) - 1, n_neg).astype(int)
        for idx in choose:
            pts.append([int(nxs[idx]), int(nys[idx])])
            lbls.append(0)
    return pts, lbls


def _centroid_from_polygon(segmentation):
    """
    segmentation: flat list [x0,y0,x1,y1,...]
    returns (cx,cy) as floats
    """
    pts = np.array(segmentation).reshape(-1, 2)
    if pts.shape[0] == 0:
        return None
    # polygon centroid formula
    x = pts[:, 0]
    y = pts[:, 1]
    area = 0.5 * np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]) if pts.shape[0] > 2 else 0
    if abs(area) < 1e-6:
        # fallback to mean
        return float(np.mean(x)), float(np.mean(y))
    factor = 1 / (6 * area)
    cx = factor * np.sum((x[:-1] + x[1:]) * (x[:-1] * y[1:] - x[1:] * y[:-1]))
    cy = factor * np.sum((y[:-1] + y[1:]) * (x[:-1] * y[1:] - x[1:] * y[:-1]))
    return float(cx), float(cy)


class VFAutoPropagator(VFTrackerBase):
    """
    Use SAM on the annotated frame to compute a mask per-annotation, sample positive
    points inside the mask and negative points in the surrounding ring, then pass
    these per-object prompts to SAM2VideoPredictor to propagate masks across frames.
    """

    def __init__(
        self,
        project,
        video_path,
        start_frame,
        end_frame,
        initial_annotations,
        frame_step=1,
        output_type="bbox",
        sam_model="sam2.1_t.pt",
        device="cpu",
    ):
        super().__init__(
            project, video_path, start_frame, end_frame, initial_annotations, frame_step, device=device
        )
        self.output_type = output_type
        self.sam_model = sam_model
        # build simple prompts list so we keep label order
        self.prompts = []
        for anno in self.initial_annotations:
            label = anno.get("label", "object")
            if "bbox" in anno:
                x, y, w, h = anno["bbox"]
                self.prompts.append({"type": "bbox", "data": [x, y, x + w, y + h], "label": label})
            elif "segmentation" in anno:
                self.prompts.append({"type": "segmentation", "data": anno["segmentation"], "label": label})
            elif "points" in anno and anno["points"]:
                # use first point if multiple provided
                self.prompts.append({"type": "point", "data": anno["points"][0], "label": label})
            else:
                logger.warning(f"Skipping annotation without bbox/segmentation/points: {anno}")
        if not self.prompts:
            raise ValidationFailed("No valid initial annotations found", given=len(self.initial_annotations))

    def _annotations_from_mask(self, mask, label: str, frame_index: int) -> list[Annotation]:
        """Turn one propagated mask into the shape the project asked for."""
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            logger.warning(f"No contour found for {label} at frame {frame_index}")
            return []
        cnt = max(contours, key=cv2.contourArea)
        if self.output_type == "mask":
            epsilon = 0.001 * cv2.arcLength(cnt, True)
            segmentation = cv2.approxPolyDP(cnt, epsilon, True).flatten().tolist()
            if len(segmentation) < 6:
                logger.warning(f"Degenerate contour for {label} at frame {frame_index}")
                return []
            return [
                Annotation(
                    label=label,
                    kind=AnnotationKind.POLYGON,
                    polygon=Polygon.from_flat(segmentation),
                    confidence=1.0,
                )
            ]
        box = self._clamped_box(cv2.boundingRect(cnt))
        if box is None:
            logger.warning(f"Degenerate box for {label} at frame {frame_index}")
            return []
        return [Annotation(label=label, kind=AnnotationKind.RECT, box=box, confidence=1.0)]

    def _run_core(self):
        temp_video = None
        try:
            self.status = "running"
            self.progress = 0
            self._get_frame_data()
            if not self.frame_data:
                raise ValidationFailed(
                    "No frames in range", start_frame=self.start_frame, end_frame=self.end_frame
                )
            first_frame_num = self.frame_data[0].frame_number

            # read annotated (first) frame
            cap = cv2.VideoCapture(self.video_path)
            cap.set(cv2.CAP_PROP_POS_FRAMES, first_frame_num)
            ret, frame_bgr = cap.read()
            cap.release()
            if not ret:
                # retry once
                cap = cv2.VideoCapture(self.video_path)
                cap.set(cv2.CAP_PROP_POS_FRAMES, first_frame_num)
                ret, frame_bgr = cap.read()
                cap.release()
            if not ret:
                raise InferenceFailed(
                    "Failed to read annotated frame", frame=first_frame_num, video=self.video_path
                )

            # convert to RGB for ultralytics SAM
            frame_rgb = frame_bgr[:, :, ::-1]

            # ensure model file exists
            model_path = get_or_download_model(self.sam_model)

            sam_init = SAM(model_path)

            # For each prompt, compute a mask on the annotated frame and sample pos/neg points
            points_per_object = []
            labels_per_object = []
            object_labels = []  # label strings to preserve mapping

            for p in self.prompts:
                mask = None
                try:
                    if p["type"] == "bbox":
                        # call SAM with bbox (xyxy)
                        mask = first_mask(sam_init(frame_rgb, bboxes=[p["data"]], verbose=False, save=False))
                    elif p["type"] == "segmentation":
                        # compute centroid and call SAM with a point
                        centroid = _centroid_from_polygon(p["data"])
                        if centroid is None:
                            logger.warning("Could not compute centroid, skipping object")
                            continue
                        cx, cy = centroid
                        mask = first_mask(
                            sam_init(
                                frame_rgb, points=[[int(cx), int(cy)]], labels=[1], verbose=False, save=False
                            )
                        )
                    elif p["type"] == "point":
                        px, py = p["data"]
                        mask = first_mask(
                            sam_init(
                                frame_rgb, points=[[int(px), int(py)]], labels=[1], verbose=False, save=False
                            )
                        )
                except Exception as exc:
                    logger.warning(f"SAM init inference failed for prompt {p}: {exc}")
                    mask = None

                # fallbacks if SAM didn't return a mask
                if mask is None:
                    if p["type"] == "bbox":
                        # create mask by filling bbox region
                        x1, y1, x2, y2 = map(int, p["data"])
                        mask = np.zeros((frame_rgb.shape[0], frame_rgb.shape[1]), dtype=np.uint8)
                        x2 = min(x2, mask.shape[1] - 1)
                        y2 = min(y2, mask.shape[0] - 1)
                        mask[y1 : y2 + 1, x1 : x2 + 1] = 1
                        logger.info("Using bbox-as-mask fallback")
                    elif p["type"] == "segmentation":
                        # rasterize polygon
                        pts = np.array(p["data"]).reshape(-1, 2).astype(np.int32)
                        mask = np.zeros((frame_rgb.shape[0], frame_rgb.shape[1]), dtype=np.uint8)
                        if pts.shape[0] >= 3:
                            cv2.fillPoly(mask, [pts], 1)
                            logger.info("Using polygon-as-mask fallback")
                        else:
                            logger.warning("Invalid segmentation fallback; skipping object")
                            continue
                    elif p["type"] == "point":
                        # small disk around point
                        px, py = int(p["data"][0]), int(p["data"][1])
                        mask = np.zeros((frame_rgb.shape[0], frame_rgb.shape[1]), dtype=np.uint8)
                        cv2.circle(mask, (px, py), radius=5, color=1, thickness=-1)
                        logger.info("Using point-disk fallback")

                # sample positive and negative points from mask
                pts, lbls = sample_pos_neg_from_mask(mask, n_pos=6, n_neg=12, neg_dilate=25)
                # ensure at least one positive
                if not any(l == 1 for l in lbls):
                    ys, xs = np.where(mask > 0)
                    if len(xs) > 0:
                        cx = int(np.mean(xs))
                        cy = int(np.mean(ys))
                        pts.insert(0, [cx, cy])
                        lbls.insert(0, 1)
                    else:
                        # as last resort use centroid of bbox or provided point
                        if p["type"] == "bbox":
                            x1, y1, x2, y2 = map(int, p["data"])
                            cx = (x1 + x2) // 2
                            cy = (y1 + y2) // 2
                            pts.insert(0, [cx, cy])
                            lbls.insert(0, 1)
                        elif p["type"] == "point":
                            px, py = int(p["data"][0]), int(p["data"][1])
                            pts.insert(0, [px, py])
                            lbls.insert(0, 1)

                if not pts:
                    logger.warning(f"Could not create point prompt for object {p}; skipping")
                    continue

                points_per_object.append(pts)
                labels_per_object.append(lbls)
                object_labels.append(p["label"])

            # free single-image sam_init
            del sam_init

            if not points_per_object:
                raise InferenceFailed(
                    "Failed to build any per-object point prompts from annotated frame",
                    prompts=len(self.prompts),
                )

            # Prepare temp video segment (extract exactly len(self.frame_data) frames)
            temp_video = os.path.join(TMP_FOLDER, f"temp_video_{int(time.time())}.mp4")
            os.makedirs(TMP_FOLDER, exist_ok=True)
            cap = cv2.VideoCapture(self.video_path)
            # We will use explicit per-frame seeks to robustly extract exact frames
            self.video_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            self.video_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            self.fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            out = cv2.VideoWriter(temp_video, fourcc, self.fps, (self.video_w, self.video_h))

            num_frames = len(self.frame_data)
            frame_count = 0
            while frame_count < num_frames:
                target_pos = first_frame_num + frame_count
                # absolute seek per-frame (retry once on failure)
                cap.set(cv2.CAP_PROP_POS_FRAMES, target_pos)
                ret, frame = cap.read()
                if not ret:
                    logger.warning(f"Failed to read frame {target_pos}; retrying once...")
                    cap.set(cv2.CAP_PROP_POS_FRAMES, target_pos)
                    ret, frame = cap.read()
                    if not ret:
                        logger.error(f"Retry failed for frame {target_pos}; skipping this frame")
                        frame_count += 1
                        continue
                out.write(frame)
                frame_count += 1
            out.release()
            cap.release()
            if frame_count < num_frames:
                logger.warning(
                    f"Only extracted {frame_count}/{num_frames} frames; video may be shorter than expected"
                )
            if frame_count == 0:
                raise InferenceFailed(
                    "No frames extracted for segment", video=self.video_path, start_frame=first_frame_num
                )

            # instantiate SAM2VideoPredictor with same model
            model_path = get_or_download_model(self.sam_model)
            overrides = dict(
                conf=0.25,
                task="segment",
                mode="predict",
                imgsz=640,
                model=model_path,
                save=False,
                verbose=False,
                device=self.device,
            )
            predictor = SAM2VideoPredictor(overrides=overrides)

            # Prepare prompt args: ultralytics supports lists-of-lists for per-object points/labels
            prompt_args = {"points": points_per_object, "labels": labels_per_object}

            # run predictor (stream=True yields per-frame results)
            results = predictor(temp_video, **prompt_args, stream=True)
            results_dict: dict[int, list[Annotation]] = {}

            for i, res in enumerate(results):
                frame_num = first_frame_num + i
                self.progress = (i + 1) / frame_count * 100
                masks = ultralytics_masks(res)
                if masks is None:
                    # forward-fill previous frame if available
                    if i > 0 and (frame_num - 1) in results_dict:
                        results_dict[frame_num] = list(results_dict[frame_num - 1])
                    continue

                annos = []
                # masks axis 0 corresponds to objects; map to object_labels order
                for j in range(min(masks.shape[0], len(object_labels))):
                    annos.extend(
                        self._annotations_from_mask((masks[j] > 0).astype(np.uint8), object_labels[j], i)
                    )

                if annos:
                    results_dict[frame_num] = annos

            # optionally fill missing (only meaningful for bbox outputs)
            if self.output_type != "mask":
                self.fill_missing_segments(results_dict)
            self.results = results_dict
            self.average_multiples_of_30()

            # cleanup
            if os.path.exists(temp_video):
                os.unlink(temp_video)
            self.status = "completed"
            del predictor
            if self.device.startswith("cuda"):
                import torch

                torch.cuda.empty_cache()
            import gc

            gc.collect()
            logger.info(f"SAM2 propagation (prepared from annotated frame) completed for {self.video_path}")

        except Exception as exc:  # noqa: BLE001 - re-raised typed by _fail
            if temp_video and os.path.exists(temp_video):
                os.unlink(temp_video)
            self._fail("SAM2 propagation failed", exc)


class VFTracker:
    """
    API wrapper for object tracking across video frames.
    """

    def __init__(
        self,
        project,
        video_path,
        start_frame,
        end_frame,
        initial_annotations,
        method="cv2",
        tracker_type="csrt",
        use_keyframes=False,
        frame_step=1,
        output_type="bbox",
        sam_model="sam2.1_t.pt",
        device="cpu",
    ):
        if method == "cv2":
            self.impl = CV2Tracker(
                project,
                video_path,
                start_frame,
                end_frame,
                initial_annotations,
                tracker_type=tracker_type,
                use_keyframes=use_keyframes,
                frame_step=frame_step,
            )
        elif method == "interpolate":
            self.impl = VFInterpolator(
                project, video_path, start_frame, end_frame, initial_annotations, frame_step=frame_step
            )
        elif method == "sam2":
            self.impl = VFAutoPropagator(
                project,
                video_path,
                start_frame,
                end_frame,
                initial_annotations,
                frame_step=frame_step,
                output_type=output_type,
                sam_model=sam_model,
                device=device,
            )
        else:
            raise ValidationFailed(
                "Unsupported method", method=method, options=["cv2", "interpolate", "sam2"]
            )

    def run(self):
        return self.impl.run()

    def run_threaded(self, callback=None):
        return self.impl.run_threaded(callback)

    def get_status(self):
        return self.impl.get_status()

    def push_to_db(self):
        return self.impl.push_to_db()
