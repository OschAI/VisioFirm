"""The ways of tracking: which this host can run, and the options of each."""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from typing import Literal

from visiofirm.errors import ValidationFailed
from visiofirm.inference.hub import SAM2_CHOICES, SAM2_MODELS
from visiofirm.inference.registry import ultralytics_installed
from visiofirm.inference.tracking.opencv import OPENCV_TRACKERS, opencv_tracker

TrackMethod = Literal["cv2", "interpolate", "sam2", "flow", "pose"]
TrackKind = Literal["shape", "keypoints"]
OutputType = Literal["bbox", "mask"]


def available_methods() -> list[TrackMethod]:
    """The methods this host can run: SAM 2.1 needs the inference extra, pose the ultralytics one."""
    methods: list[TrackMethod] = ["interpolate", "flow"]
    if OPENCV_TRACKERS:
        methods.append("cv2")
    if all(importlib.util.find_spec(name) is not None for name in ("torch", "transformers")):
        methods.append("sam2")
    if ultralytics_installed():
        methods.append("pose")
    return methods


@dataclass(frozen=True, slots=True)
class TrackSettings:
    """How to track: the method and the options that apply to it."""

    method: TrackMethod = "cv2"
    kind: TrackKind = "shape"
    tracker_type: str | None = None  # the best there is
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
        check_method(self.method, self.kind)

    @property
    def tracker(self) -> str:
        """The OpenCV tracker of method ``cv2``."""
        return opencv_tracker(self.tracker_type)

    @property
    def origin(self) -> str:
        return f"tracker:{self.tracker if self.method == 'cv2' else self.method}"

    @property
    def model(self) -> str:
        """What the run records as its model."""
        if self.method == "pose":
            return self.pose_model
        if self.method == "sam2":
            return self.sam_model
        return self.tracker if self.method == "cv2" else self.method


def check_method(method: str, kind: str) -> None:
    if kind == "keypoints":
        if method not in ("interpolate", "flow", "pose"):
            raise ValidationFailed("Keypoints track with interpolate, flow or pose", method=method)
    elif method in ("flow", "pose"):
        raise ValidationFailed("flow and pose track keypoints, not shapes", method=method)
