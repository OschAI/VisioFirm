"""The fixed words of the domain: kinds of annotation and project, and the states work goes through."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal


class AnnotationKind(StrEnum):
    """Geometry carried by a single annotation."""

    RECT = "rect"
    OBBOX = "obbox"
    POLYGON = "polygon"
    CLASSIFICATION = "classification"
    BOX3D = "box3d"
    # The pixels of one class on one image, run-length encoded.
    MASK = "mask"
    # A pose skeleton: [[x, y, v], ...] in template order, in the geometry column.
    KEYPOINTS = "keypoints"
    # An open line through [[x, y], ...] points, in the geometry column.
    POLYLINE = "polyline"
    # One point {x, y}, in the geometry column.
    POINT = "point"
    # Any other registry type's own geometry, as JSON; its task names the type.
    GEOMETRY = "geometry"


# What a project's items are: photographs, a video's frames, or 3D scenes.
Media = Literal["image", "video", "scene"]


class SetupType(StrEnum):
    """What a project asks its annotators to produce."""

    BOUNDING_BOX = "Bounding Box"
    ORIENTED_BOUNDING_BOX = "Oriented Bounding Box"
    SEGMENTATION = "Segmentation"
    CLASSIFICATION = "Classification"
    VIDEO_DETECTION = "Video Detection"
    VIDEO_SEGMENTATION = "Video Segmentation"
    VIDEO_KEYPOINTS = "Video Keypoints"
    BOUNDING_BOX_3D = "3D Bounding Box"
    # Point clouds and meshes imported as they are: no photograph, one 3D view.
    SCENE_3D = "3D Scene"
    # A class for every pixel: one mask per class per image, never overlapping.
    SEMANTIC_SEGMENTATION = "Semantic Segmentation"
    # Images with several tasks, each of its own annotation type.
    MULTI_TASK = "Multi-task"
    # Text regions transcribed in reading order, with optional entity classes.
    OCR = "Text Recognition (OCR)"

    @property
    def media(self) -> Media:
        """What the items are. The geometry is no longer the preset's: it is each task's type."""
        if self.is_video:
            return "video"
        return "scene" if self.is_scene else "image"

    @property
    def preset_type(self) -> str | None:
        """The annotation type of the one task this preset starts with; none for Multi-task."""
        return _PRESET_TYPE.get(self)

    @property
    def is_video(self) -> bool:
        return self in (SetupType.VIDEO_DETECTION, SetupType.VIDEO_SEGMENTATION, SetupType.VIDEO_KEYPOINTS)

    @property
    def is_scene(self) -> bool:
        """Annotates imported point clouds and meshes rather than images."""
        return self is SetupType.SCENE_3D

    @property
    def is_ocr(self) -> bool:
        """Text regions transcribed in reading order."""
        return self is SetupType.OCR


# Each preset is a project with one task of this annotation type (``visiofirm.annotypes``).
_PRESET_TYPE: dict[SetupType, str] = {
    SetupType.BOUNDING_BOX: "box",
    SetupType.ORIENTED_BOUNDING_BOX: "obb",
    SetupType.SEGMENTATION: "polygon",
    SetupType.CLASSIFICATION: "classification",
    SetupType.VIDEO_DETECTION: "box",
    SetupType.VIDEO_SEGMENTATION: "polygon",
    SetupType.VIDEO_KEYPOINTS: "keypoints",
    SetupType.BOUNDING_BOX_3D: "box3d",
    SetupType.SCENE_3D: "box3d",
    SetupType.SEMANTIC_SEGMENTATION: "mask",
    SetupType.OCR: "text_region",
}

# Which axis of a 3D scene's file points up, for levelling its view. "auto"
# reads it off the scan; see ``visiofirm.services.scenes.levelling``.
UpAxis = Literal["auto", "+z", "+y", "-y"]
# A converted scene's view can also be flipped, when its up was guessed upside down.
SceneUp = Literal[UpAxis, "flip"]

# Who may create an account on /auth/register: anyone, only someone holding an
# invitation, or nobody (accounts then come from the CLI or SSO).
SignupMode = Literal["open", "invite", "closed"]
# What an administrator can do to an account.
UserActionName = Literal[
    "disable", "enable", "reset_two_factor", "make_admin", "remove_admin", "sign_out_everywhere"
]
# Where an unexpected error happened, and what an administrator decided about it.
IncidentSource = Literal["server", "browser", "job", "agent"]
IncidentStatus = Literal["open", "resolved", "ignored"]

# The team workflow (``visiofirm.services.workflow``): where an image stands,
# which queue a task is in, and where a skipped or rejected image goes next.
Stage = Literal["new", "in_progress", "submitted", "in_review", "rework", "done"]
QueueKind = Literal["annotate", "review"]
SkipRouting = Literal["requeue", "others", "ignore"]
RejectRouting = Literal["same", "others", "none"]
