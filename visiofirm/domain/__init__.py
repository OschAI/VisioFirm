"""Internal value objects.

Plain frozen dataclasses, deliberately not pydantic: these never cross the
process boundary, so they want cheap construction and structural equality
rather than coercion.  Pydantic models live in ``visiofirm.schemas`` and
describe what clients send and receive.
"""

from visiofirm.domain.annotations import Annotation, AnnotationHead
from visiofirm.domain.box3d import Box3D
from visiofirm.domain.records import FrameRecord, ImageRecord, VideoRecord, VideoTrack
from visiofirm.domain.shapes import BBox, Mask, Polygon
from visiofirm.domain.vocabulary import (
    AnnotationKind,
    IncidentSource,
    IncidentStatus,
    Media,
    QueueKind,
    RejectRouting,
    SceneUp,
    SetupType,
    SignupMode,
    SkipRouting,
    Stage,
    UpAxis,
    UserActionName,
)

__all__ = [
    "Annotation",
    "AnnotationHead",
    "AnnotationKind",
    "BBox",
    "Box3D",
    "FrameRecord",
    "ImageRecord",
    "IncidentSource",
    "IncidentStatus",
    "Mask",
    "Media",
    "Polygon",
    "QueueKind",
    "RejectRouting",
    "SceneUp",
    "SetupType",
    "SignupMode",
    "SkipRouting",
    "Stage",
    "UpAxis",
    "UserActionName",
    "VideoRecord",
    "VideoTrack",
]
