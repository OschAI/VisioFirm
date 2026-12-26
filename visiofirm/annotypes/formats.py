"""Every format that VisioFirm exports to, and the annotation types and media it fits.

The one table of them: the exporter, ``GET /annotation-types``, and through that the SDK, the assistant and the
page's menus take it from the ``exporters`` of a type, which VisioFirm's own have from here. What writes a format
is in ``services.exports``, above this package, and is handed in with :func:`provide`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import IO

from visiofirm.annotypes.base import AnnotationType, ExportJob, TaskExporter
from visiofirm.domain import Media

Writer = Callable[[ExportJob], IO[bytes]]


@dataclass(frozen=True, slots=True)
class Format:
    """One format, for the types and media that one writer serves."""

    key: str
    media: frozenset[Media]
    types: frozenset[str]
    writer: str


def _images(key: str, *types: str, writer: str = "") -> Format:
    return Format(key, frozenset({"image"}), frozenset(types), writer or key)


def _videos(key: str, *types: str, writer: str = "") -> Format:
    return Format(key, frozenset({"video"}), frozenset(types), writer or key)


def _scenes(key: str) -> Format:
    return Format(key, frozenset({"image", "scene"}), frozenset({"box3d"}), key)


_SHAPES = ("box", "polygon")
_DRAWN = (*_SHAPES, "polyline", "point")  # what every labelling program can draw

FORMATS = (
    _images("COCO", *_DRAWN, "keypoints", "mask"),
    _images("YOLO", *_SHAPES, "obb", "keypoints"),
    _images("PASCAL_VOC", "box"),
    _images("CSV", "box", "obb", "classification", "keypoints", "polyline", "point", "box3d"),
    _images("CSV", "text_region", writer="CSV of texts"),
    _images("MASK", *_SHAPES),
    _images("MASK", "mask", writer="MASK of label maps"),
    _images("DOTA", "obb"),
    _images("CVAT_XML", *_DRAWN, "keypoints"),
    _videos("CVAT_XML", *_SHAPES, "keypoints", writer="CVAT_XML of videos"),
    _images("LABEL_STUDIO", *_DRAWN, "obb", "classification"),
    _images("LABELME", *_DRAWN),
    _videos("COCO_VIDEO", *_SHAPES, "keypoints"),
    _videos("COCO_SEG_VIDEO", *_SHAPES),
    _videos("MOT", "box"),
    _videos("MASK_SEQUENCE", "polygon"),
    _videos("MASK_VIDEO", "polygon"),
    _scenes("KITTI_3D"),
    _scenes("NUSCENES"),
    _images("COCO_TEXT", "text_region"),
    _images("ICDAR_2013", "text_region"),
    _images("ICDAR_2015", "text_region"),
    _images("PAGE_XML", "text_region"),
    _images("PADDLEOCR", "text_region"),
    _images("TXT", "text_region"),
    _images("JSONL", "text_region"),
)

_writers: dict[str, Writer] = {}


def provide(writers: Mapping[str, Writer]) -> None:
    """What writes each ``writer`` of the table, from the package that has them."""
    _writers.update(writers)


def exporters_of(key: str) -> dict[str, TaskExporter]:
    """VisioFirm's exports of its own type ``key``."""
    rows = [row for row in FORMATS if key in row.types]
    names = dict.fromkeys(row.key for row in rows)
    return {name: _exporter([row for row in rows if row.key == name]) for name in names}


def _exporter(rows: list[Format]) -> TaskExporter:
    def write(job: ExportJob) -> IO[bytes]:
        of_videos = job.videos is not None
        chosen = next(row for row in rows if ("video" in row.media) is of_videos)
        return _writers[chosen.writer](job)

    return TaskExporter(frozenset[Media]().union(*(row.media for row in rows)), write)


def formats_of(kind: AnnotationType) -> dict[str, list[Media]]:
    """Each format a task of ``kind`` exports to, and the media it serves."""
    return {key: sorted(own.media) for key, own in kind.exporters.items()}


def export_formats(kind: AnnotationType, media: Media) -> list[str]:
    """The formats a task of ``kind`` exports to on ``media``."""
    return sorted(key for key, own in kind.exporters.items() if media in own.media)
