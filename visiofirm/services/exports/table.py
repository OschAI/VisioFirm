"""What writes each format of :mod:`visiofirm.annotypes.formats`, and the two that take a whole project."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import IO
from zipfile import ZipFile

from visiofirm.annotypes import ExportJob
from visiofirm.annotypes.formats import Writer, provide
from visiofirm.services.exports import (
    coco,
    coco_text,
    csv,
    cvat,
    dota,
    icdar,
    jsonl,
    label_maps,
    labelme,
    labelstudio,
    masks,
    mot,
    paddleocr,
    page_xml,
    parquet,
    scenes,
    txt,
    voc,
    yolo,
)
from visiofirm.services.exports.archive import packed
from visiofirm.services.exports.contents import Contents, read_contents
from visiofirm.services.exports.project_records import ItemRecord
from visiofirm.services.exports.video_frames import VideoContents, read_videos


def _images(fill: Callable[[Contents, ZipFile], None], *, settle: bool = True) -> Writer:
    def write(job: ExportJob) -> IO[bytes]:
        splits = dict(job.splits or {})
        contents = read_contents(job.repo, splits, settle=settle, unannotated=job.unannotated)
        return packed(partial(fill, contents))

    return write


def _videos(fill: Callable[[VideoContents, ZipFile], None]) -> Writer:
    def write(job: ExportJob) -> IO[bytes]:
        return packed(partial(fill, read_videos(job)))

    return write


WRITERS: dict[str, Writer] = {
    "COCO": _images(coco.write_images),
    "YOLO": _images(yolo.write_images),
    "PASCAL_VOC": _images(voc.write_images),
    "CSV": _images(csv.write_images),
    "CSV of texts": _images(csv.write_texts),
    "MASK": _images(masks.write_images),
    # Not settled first: drawing the label map settles the masks as it goes.
    "MASK of label maps": _images(label_maps.write_images, settle=False),
    "DOTA": _images(dota.write_images),
    "CVAT_XML": _images(cvat.write_images),
    "CVAT_XML of videos": _videos(cvat.write_videos),
    "LABEL_STUDIO": _images(labelstudio.write_images),
    "LABELME": _images(labelme.write_images),
    "COCO_VIDEO": _videos(coco.write_videos),
    "COCO_SEG_VIDEO": _videos(coco.write_videos),
    "MOT": _videos(mot.write_videos),
    "MASK_SEQUENCE": _videos(masks.write_sequence),
    "MASK_VIDEO": _videos(masks.write_mask_videos),
    "KITTI_3D": _images(scenes.write_kitti),
    "NUSCENES": _images(scenes.write_nuscenes),
    "COCO_TEXT": _images(coco_text.write_images),
    "ICDAR_2013": _images(icdar.write_2013),
    "ICDAR_2015": _images(icdar.write_2015),
    "PAGE_XML": _images(page_xml.write_images),
    "PADDLEOCR": _images(paddleocr.write_images),
    "TXT": _images(txt.write_images),
    "JSONL": _images(jsonl.write_texts),
}
provide(WRITERS)


@dataclass(frozen=True, slots=True)
class UnifiedFormat:
    """A format that takes every task of a project, whatever its type."""

    ending: str
    encode: Callable[[Sequence[ItemRecord]], bytes]


UNIFIED_FORMATS = {
    "VISIOFIRM_JSONL": UnifiedFormat("jsonl", jsonl.encode_items),
    "VISIOFIRM_PARQUET": UnifiedFormat("parquet", parquet.encode_items),
}
