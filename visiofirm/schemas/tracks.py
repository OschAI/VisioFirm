"""Wire contracts for video: tracking an object, and the persistent tracks."""

from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, NonNegativeInt, model_validator

from visiofirm.config import DevicePreference, Gpu
from visiofirm.schemas.annotations import AnnotationIn, SaveOptions
from visiofirm.schemas.base import Kept, Schema
from visiofirm.schemas.names import ClassLabel

MAX_SAVED_FRAMES = 10_000  # of a video, in one request


class TrackingOptions(Schema):
    """What this host can track with, so a client offers only what will run."""

    methods: list[Literal["cv2", "interpolate", "sam2", "flow", "pose"]]
    opencv_trackers: list[str] = Field(description="OpenCV trackers in the installed cv2 build, best first.")
    opencv_missing: list[str] = Field(
        default_factory=list,
        description="OpenCV trackers this server lacks, as another package replaced VisioFirm's OpenCV.",
    )
    opencv_hint: str | None = Field(
        default=None, description="The command that brings the missing ones back."
    )
    sam_models: list[str] = Field(description="SAM 2.1 checkpoints for method 'sam2'.")
    cuda_available: bool
    gpu: Gpu | None = Field(
        default=None, description="The GPU this host has: NVIDIA's (cuda), Apple's (mps) or none."
    )


class TrackRequest(Schema):
    method: Literal["cv2", "interpolate", "sam2", "flow", "pose"] = "cv2"
    kind: Literal["shape", "keypoints"] = Field(
        default="shape", description="keypoints: track skeleton joints instead of boxes."
    )
    tracker_type: Literal["csrt", "kcf", "mil", "boosting", "medianflow", "tld", "mosse"] | None = Field(
        default=None,
        description="For method 'cv2'. Without it the best the server has: csrt, if it is there.",
    )
    start_frame: int = Field(ge=0)
    end_frame: int = Field(ge=0)
    annotations: list[AnnotationIn] = Field(min_length=1)
    use_keyframes: bool = False
    output_type: Literal["bbox", "mask"] = "bbox"
    sam_model: str = Field(
        default="facebook/sam2.1-hiera-tiny", description="A SAM 2 / 2.1 checkpoint VisioFirm knows."
    )
    pose_model: str = Field(
        default="yolo26n-pose.pt", description="A YOLO-pose weight for method 'pose' (needs [ultralytics])."
    )
    device: DevicePreference = "auto"
    bbox_padding_px: int = Field(default=0, ge=0)


class TrackCreate(Schema):
    """A new persistent track on a video."""

    label: ClassLabel = Field(min_length=1)
    attributes: dict[str, JsonValue] | None = Field(
        default=None, description="Per-track attribute values (scope: track)."
    )


class WholeTrackChange(Schema):
    """A change of a whole track, on every frame that it is on."""

    etags: dict[int, str] | None = Field(
        default=None,
        description="The ``etag`` of each frame that the track is on, by frame number, as you read them. "
        "Where somebody saved one since, or put the track on another, nothing is changed: 409 "
        "``frames_changed``, with the ``frames``. Without it the change is of what is there.",
    )


class TrackUpdate(WholeTrackChange):
    """What to change on a track; anything omitted is kept."""

    label: Kept[Annotated[ClassLabel, Field(min_length=1)]] = None
    attributes: dict[str, JsonValue] | None = None


class TrackSplit(WholeTrackChange):
    at_frame: int = Field(ge=0, description="The first frame of the new track.")


class TrackMerge(WholeTrackChange):
    into: int = Field(ge=1, description="The track that gets the objects, of the same video and class.")


class TrackOut(Schema):
    id: int
    video_id: int
    label: str
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    created_by: int | None = None
    created_at: str | None = None


class TrackChanged(Schema):
    """What a change of a whole track left."""

    track: TrackOut | None = Field(
        default=None, description="The new track of a split, the one merged into; none after a deletion."
    )
    etags: dict[int, str] = Field(description="Each frame that changed, with the ``etag`` it has now.")


class TrackValues(Schema):
    label: ClassLabel = Field(min_length=1)
    attributes: dict[str, JsonValue] = Field(default_factory=dict)


class TrackPutBack(TrackValues):
    """A track as it is to be, beside the frames it is on."""

    id: int = Field(ge=1)
    was: TrackValues | None = Field(
        default=None,
        description="The track as you read it: 409 where it is otherwise by now. Without it, the track is "
        "gone: a new one is made, for the objects sent with this ``id``.",
    )


class FrameSave(Schema):
    annotations: list[AnnotationIn] = Field(description="All that is to be on the frame.")
    etag: str | None = Field(
        default=None, description="The frame's ``etag`` as you read it: 409 where somebody saved it since."
    )


class VideoSave(SaveOptions):
    """Some frames of a video, and tracks they are on, to be stored together."""

    frames: dict[NonNegativeInt, FrameSave] = Field(description=f"By frame number, 1 to {MAX_SAVED_FRAMES}.")
    tracks: list[TrackPutBack] = Field(
        default_factory=list, description="Each once; a new one with an object on these frames."
    )

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if not 0 < len(self.frames) <= MAX_SAVED_FRAMES:
            raise ValueError(f"One save holds 1 to {MAX_SAVED_FRAMES} frames, not {len(self.frames)}")
        times = Counter(track.id for track in self.tracks)
        if twice := [track_id for track_id, sent in times.items() if sent > 1]:
            raise ValueError(f"tracks names track {twice[0]} more than once")
        used = {a.track_id for frame in self.frames.values() for a in frame.annotations}
        if unused := [track.id for track in self.tracks if track.was is None and track.id not in used]:
            raise ValueError(f"tracks makes track {unused[0]} anew, and no object is on it")
        return self


class VideoSaved(Schema):
    etags: dict[int, str] = Field(description="The ``etag`` each frame has now.")
    tracks: dict[int, TrackOut] = Field(description="The tracks sent, by the ``id`` they were sent with.")


class TrackAttributeSet(Schema):
    """Set one attribute on a track: the whole track, this frame, until the next change, or to the end."""

    key: str
    value: JsonValue = None
    from_frame: int | None = Field(default=None, ge=0)
    until: Literal["next", "end", "frame"] = "next"


class TrackAttributeOut(Schema):
    track_id: int
    key: str
    value: JsonValue = None
    scope: Literal["track", "frame"]
    from_frame: int | None = None
    until: Literal["next", "end", "frame"] | None = None
    frames: list[int] = Field(default_factory=list)
    updated: int = 0
