"""What an annotation type is: the protocol every type implements.

A project holds tasks, and each task has one annotation type: a box, a
polygon, an image's class... The type answers every question the rest of
VisioFirm used to ask of the project's setup type: what geometry a client
may send, how it is checked and stored, how two people's objects are
compared, and which formats it exports to.

This is a **provisional** plugin API in 2.0: types outside VisioFirm register
through the ``visiofirm.annotation_types`` entry point (see
:mod:`visiofirm.annotypes`), and it may still change before it is declared
stable in a later 2.x.

Storage is not the type's business. The six types VisioFirm has always had
keep the columns they always had (a box's ``x, y, width, height``, a
polygon's ``segmentation``...), so no row moves; every other type stores its
geometry as JSON in the ``geometry`` column, with the kind ``geometry``, and
reads it back through :meth:`AnnotationType.geometry_of`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import IO, TYPE_CHECKING, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from visiofirm.annotypes.export_source import ExportSource
from visiofirm.domain import Annotation, AnnotationKind, BBox, Media

if TYPE_CHECKING:
    from visiofirm.schemas.annotations import AnnotationIn
    from visiofirm.services.exports.video_frames import VideoExport

# Where a type's answers live: an object on the canvas, one value per item,
# or a span of time on a video's timeline.
Scope = Literal["object", "item", "timeline"]


class NoOptions(BaseModel):
    """The per-task options of a type that has none."""

    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True, slots=True)
class ExportJob:
    """One task's share of an export: its repository and what to write.

    ``repo`` is the project, or a version of it. It is scoped to the task, so its
    classes and annotations are that task's alone. An image export has ``splits`` (split name to image paths);
    a video export has ``videos``. ``unannotated`` are the paths among ``splits`` of images that nobody annotated
    for this task, nor found empty: a format that can say so does, as they are no true negatives.
    """

    repo: ExportSource
    splits: Mapping[str, list[str]] | None = None
    videos: Sequence[VideoExport] | None = None
    extract_frames: bool = False
    semantic: bool = False
    unannotated: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class TaskExporter:
    """One export format of a type, for the media it can describe."""

    media: frozenset[Media]
    write: Callable[[ExportJob], IO[bytes]]


@dataclass(frozen=True, slots=True)
class Agreement:
    """How alike two people's objects of this type are, 0 to 1: IoU, OKS, CER, a time window..."""

    name: str
    score: Callable[[Annotation, Annotation], float]


class AnnotationType(Protocol):
    """An annotation type: everything VisioFirm needs to know to host a task of it."""

    key: str
    """Stable identifier, e.g. ``"box"``, ``"keypoints"``; what a task stores."""
    version: int
    """Bumped when the geometry schema changes; the type upgrades older rows as it reads them."""
    label: str
    icon: str
    media: frozenset[Media]
    """The media a task of this type can be part of."""
    scope: Scope
    kind: AnnotationKind
    """What its rows carry in the ``kind`` column: a built-in geometry, or GEOMETRY."""
    geometry: type[BaseModel]
    """The geometry as clients see it; its JSON Schema documents the type in the API."""
    config: type[BaseModel]
    """The per-task options (a skeleton, OCR languages...): ``NoOptions`` when there are none."""
    agreement: Agreement | None
    """How independent passes are compared; ``None`` keeps one annotation per item."""
    exporters: Mapping[str, TaskExporter]
    """What it exports to, by the format's name; VisioFirm's own are listed in ``annotypes.formats``."""
    importers: frozenset[str]
    """Dataset formats whose files can be read into a task of this type."""
    preannotators: Sequence[str]
    """Model families that can fill a task of this type: ``detector``, ``segmenter``, ``classifier``..."""
    interpolates: bool
    """In a video, whether objects between two keyframes can be filled in."""
    shares: frozenset[Media]
    """The media in which a task of it can sit beside other tasks in one project."""

    def from_payload(self, item: AnnotationIn, media: Media) -> Annotation:
        """The annotation a client sent, checked against this type; raises ValidationFailed."""
        ...

    def from_import(
        self, label: str, *, box: BBox | None, polygon: Sequence[float] | None, rotation: float
    ) -> Annotation | None:
        """A shape read from a dataset file (COCO, YOLO...), or ``None`` when this type cannot hold it."""
        ...

    def geometry_of(self, annotation: Annotation) -> BaseModel:
        """A stored annotation's geometry, as :attr:`geometry` describes it."""
        ...

    def extent(self, annotation: Annotation) -> BBox | None:
        """The axis-aligned box it covers on the item, for crops, thumbnails and filters."""
        ...
