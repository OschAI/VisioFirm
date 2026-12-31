"""What an export of images writes, read up front: the images, their objects and the classes."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from visiofirm.annotypes import ExportSource
from visiofirm.core.fields import ClassSchema
from visiofirm.core.geometry import rotated_corners
from visiofirm.domain import Annotation, ImageRecord
from visiofirm.services import semantic
from visiofirm.services.exports.archive import note_name
from visiofirm.services.exports.picture_names import shared_names
from visiofirm.services.exports.splits import Splits
from visiofirm.services.media import sizes_before
from visiofirm.services.versions.tasks import with_labels

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Contents:
    """What a writer of images gets.

    ``shape`` is the exported task's annotation type: a box, a rotated box and a polygon task write differently.
    """

    repo: ExportSource
    shape: str
    splits: dict[str, list[ImageRecord]]
    annotations: dict[int, list[Annotation]]
    schemas: dict[str, ClassSchema]  # none missing for the annotations
    shared: dict[int, str] = field(default_factory=dict)  # by image id, see ``shared_names``
    unannotated: frozenset[str] = frozenset()  # by path: neither annotated nor found empty

    def of(self, record: ImageRecord) -> list[Annotation]:
        return self.annotations.get(record.image_id, [])

    def own_name(self, record: ImageRecord) -> str:
        """The picture's name in an archive that names a file of labels after it."""
        name = Path(record.path).name
        if own := self.shared.get(record.image_id):
            note_name(own, name)
        return own or name

    def own_stem(self, record: ImageRecord) -> str:
        return Path(self.own_name(record)).stem


def read_contents(
    repo: ExportSource, splits: Splits, *, settle: bool = True, unannotated: frozenset[str] = frozenset()
) -> Contents:
    """The images of the splits and their annotations, in a query each.

    With ``settle``, a semantic image's masks are settled into one per class, none overlapping, as its label
    map shows them.
    """
    lookup = repo.images.by_path()
    records = {name: _records(lookup, paths) for name, paths in splits.items()}
    chosen = [record for of_split in records.values() for record in of_split]
    found = repo.annotations.by_image([record.image_id for record in chosen])
    shape = repo.tasks.current().type_key
    if shape == "mask":
        for record in chosen:
            held = sizes_before.masks_as_seen(record, found.get(record.image_id, []))
            found[record.image_id] = semantic.disjoint(held, record.height, record.width) if settle else held
    schemas = with_labels(repo.classes.schemas(), (a.label for held in found.values() for a in held))
    return Contents(repo, shape, records, found, schemas, shared_names(lookup.values()), unannotated)


def _records(lookup: Mapping[str, ImageRecord], paths: Sequence[str]) -> list[ImageRecord]:
    found = []
    for path in paths:
        if (record := lookup.get(path)) is None:
            logger.warning("Export skipping %s: not registered in the project", path)
        else:
            found.append(record)
    return found


def bounds(flat: Sequence[float]) -> tuple[float, float, float, float]:
    """``(x, y, width, height)`` of a flat coordinate list."""
    xs, ys = flat[0::2], flat[1::2]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def outline(annotation: Annotation, shape: str) -> list[float]:
    """Polygon outline for an annotation, whichever geometry it carries; a plain box's among polygons too."""
    if shape == "obb" or (shape == "polygon" and annotation.polygon is None):
        return rotated_corners(annotation)
    return list(annotation.polygon.points) if annotation.polygon is not None else []


SOFTWARE = "VisioFirm"  # by which an import knows our own files


def about(repo: ExportSource) -> dict[str, object]:
    """Where an export comes from, and when it was made."""
    now = datetime.now()
    info = repo.project.info()
    return {
        "year": now.year,
        "Software": SOFTWARE,
        "contributor": "",
        "date_created": now.strftime("%Y-%m-%d"),
        "project_name": info.name,
        "project_description": info.description,
    }
