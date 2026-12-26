"""How the annotations of one task are spread over its classes, as the database counts them."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import case, func, select

from visiofirm.db.engine import connection
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, frame, video
from visiofirm.domain import AnnotationKind, Polygon
from visiofirm.schemas.classes import SizeBuckets

# COCO's small / medium thresholds, in square pixels.
_SMALL_AREA = 32**2
_MEDIUM_AREA = 96**2

_HUMAN = annotation.c.confidence.is_(None)


@dataclass(slots=True)
class ClassTally:
    """One class's annotations; of a video also the frames that have one, and their unbroken runs."""

    instances: int = 0
    predictions: int = 0
    images: int = 0
    frames: int = 0
    tracks: int = 0
    first_image: int | None = None
    sizes: SizeBuckets = field(default_factory=SizeBuckets)


@dataclass(frozen=True, slots=True)
class ObjectsPerImage:
    images: int  # with an annotation or a proposal
    annotated: int  # with an annotation
    most: int  # annotations on one image


class ClassTallies:
    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope
        # A task is one project's: naming the project too has PostgreSQL go over all images for each annotation
        # while it has not counted them, as after an import.
        self._of_task = scope.in_scope(annotation)

    def by_class(self) -> dict[str, ClassTally]:
        """By the database: reading every annotation would take seconds."""
        # A polygon's area is not its box's: those are measured one by one.
        box = annotation.c.width * annotation.c.height
        area = case((_HUMAN & (annotation.c.kind != AnnotationKind.POLYGON), box))
        numbers = select(
            annotation.c.label,
            func.count().filter(_HUMAN),
            func.count().filter(~_HUMAN),
            func.count(annotation.c.image_id.distinct()).filter(_HUMAN),
            func.min(annotation.c.image_id).filter(_HUMAN),
            func.count().filter(area < _SMALL_AREA),
            func.count().filter(area >= _SMALL_AREA, area < _MEDIUM_AREA),
            func.count().filter(area >= _MEDIUM_AREA),
        )
        with connection() as conn:
            found = {
                label: ClassTally(
                    instances=instances,
                    predictions=predictions,
                    images=images,
                    first_image=first,
                    sizes=SizeBuckets(small=small, medium=medium, large=large),
                )
                for label, instances, predictions, images, first, small, medium, large in conn.execute(
                    numbers.where(self._of_task).group_by(annotation.c.label)
                )
            }
        self._add_polygons(found)
        return found

    def _add_polygons(self, found: dict[str, ClassTally]) -> None:
        polygons = select(annotation.c.label, annotation.c.segmentation)
        chosen = (self._of_task, _HUMAN, annotation.c.kind == AnnotationKind.POLYGON)
        with connection() as conn:
            for label, points in conn.execute(polygons.where(*chosen)):
                size, sizes = Polygon.from_flat(json.loads(points)).area, found[label].sizes
                if size < _SMALL_AREA:
                    sizes.small += 1
                elif size < _MEDIUM_AREA:
                    sizes.medium += 1
                else:
                    sizes.large += 1

    def add_frames(self, found: dict[str, ClassTally]) -> None:
        """Of videos: the frames each class is on; a proposal counts too."""
        on_frames = (
            select(annotation.c.label, frame.c.video_id, frame.c.frame_number)
            .distinct()
            .join(frame, frame.c.image_id == annotation.c.image_id)
            .join(video, video.c.id == frame.c.video_id)
            .where(video.c.project_id == self._scope.project_id, self._scope.in_scope(annotation))
            .order_by(frame.c.frame_number)
        )
        last: dict[tuple[str, int], int] = {}
        with connection() as conn:
            for label, video_id, number in conn.execute(on_frames):
                tally = found.setdefault(label, ClassTally())
                tally.frames += 1
                if last.get((label, video_id)) != number - 1:
                    tally.tracks += 1
                last[label, video_id] = number

    def per_image(self) -> ObjectsPerImage:
        by_image = (
            select(func.count().filter(_HUMAN).label("objects"))
            .where(self._of_task)
            .group_by(annotation.c.image_id)
            .subquery()
        )
        objects = by_image.c.objects
        numbers = select(func.count(), func.count().filter(objects > 0), func.max(objects))
        with connection() as conn:
            images, annotated, most = conn.execute(numbers.select_from(by_image)).one()
        return ObjectsPerImage(images, annotated, most or 0)
