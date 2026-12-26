"""COCO-Text v2 JSON, one file per split, with the images."""

from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

from visiofirm.domain import Annotation, Polygon
from visiofirm.services.exports.contents import Contents, about
from visiofirm.services.exports.pictures import with_pictures
from visiofirm.services.exports.text_regions import corners, extent, in_order, meta_of, transcribed


def write_images(contents: Contents, archive: ZipFile) -> None:
    info = about(contents.repo)
    for split, records in contents.splits.items():
        images = []
        names: dict[str, None] = {}  # in the order they are met
        drawn: list[tuple[int, Annotation]] = []
        for record in with_pictures(archive, f"images/{split}", records):
            images.append(
                {
                    "id": record.image_id,
                    "file_name": Path(record.path).name,
                    "width": record.width,
                    "height": record.height,
                }
            )
            regions = in_order(contents.of(record))
            names |= dict.fromkeys(a.label for a in regions if a.label)
            drawn += [(record.image_id, a) for a in regions]
        numbers = {name: number for number, name in enumerate(names or ["text"], start=1)}
        document = {
            "info": info,
            "images": images,
            "annotations": [
                _entry(number, image_id, numbers.get(annotation.label, 1), annotation)
                for number, (image_id, annotation) in enumerate(drawn, start=1)
            ],
            "categories": [{"id": number, "name": name} for name, number in numbers.items()],
        }
        archive.writestr(f"annotations/coco_text_{split}.json", json.dumps(document, indent=2))


def _entry(number: int, image_id: int, category: int, annotation: Annotation) -> dict[str, object]:
    meta = meta_of(annotation)
    outline = corners(annotation)
    x, y, width, height = extent(annotation)
    entry: dict[str, object] = {
        "id": number,
        "image_id": image_id,
        "category_id": category,
        "bbox": [x, y, width, height],
        "area": Polygon.from_flat(outline).area if outline else width * height,
        "iscrowd": 0,
        "utf8_string": transcribed(annotation),
        "legibility": meta["legibility"],
        "language": meta["language"],
        "script": meta["script"],
        "granularity": meta["granularity"],
        "polygon": outline,
    }
    if annotation.reading_order is not None:
        entry["reading_order"] = annotation.reading_order
    if annotation.confidence is not None:
        entry["confidence"] = annotation.confidence
    return entry
