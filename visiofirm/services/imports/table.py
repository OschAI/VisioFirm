"""The formats that are read, with what reads them, in the order in which their objects are put on a picture."""

from __future__ import annotations

from visiofirm.annotypes import AnnotationType
from visiofirm.services.imports import (
    coco,
    coco_text,
    cvat,
    dota,
    icdar,
    label_maps,
    labelme,
    labelstudio,
    paddleocr,
    page_xml,
    yolo,
)
from visiofirm.services.imports.reading import Reader

READERS: dict[str, Reader] = {
    "LABEL_STUDIO": labelstudio.read,
    "LABELME": labelme.read,
    "MASK": label_maps.read,
    "COCO": coco.read,
    "CVAT_XML": cvat.read_images,
    "DOTA": dota.read,
    "YOLO": yolo.read,
    "COCO_TEXT": coco_text.read,
    "PAGE_XML": page_xml.read,
    "PADDLEOCR": paddleocr.read,
    "ICDAR": icdar.read,
}


def reader_of(key: str, kind: AnnotationType) -> Reader:
    """What reads the format into a task of this type: a COCO file's shapes become pixels for semantic masks."""
    return label_maps.read_coco if key == "COCO" and "MASK" in kind.importers else READERS[key]
