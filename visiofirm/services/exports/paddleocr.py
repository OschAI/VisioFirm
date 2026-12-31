"""PaddleOCR's labels for detection and recognition, with the crops of the texts."""

from __future__ import annotations

import json
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from PIL import Image

from visiofirm.core.pictures import UNREADABLE, upright
from visiofirm.domain import ImageRecord
from visiofirm.services.exports.archive import file_if_there, note_missing
from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.pictures import with_pictures
from visiofirm.services.exports.text_regions import extent, in_order, one_line, quad, transcribed


def write_images(contents: Contents, archive: ZipFile) -> None:
    found: list[str] = []
    read: list[str] = []
    for split, records in contents.splits.items():
        for record in with_pictures(archive, f"det/images/{split}", records):
            path = Path(record.path)
            regions = in_order(contents.of(record))
            entries = []
            for region in regions:
                flat = quad(region)
                points = [[x, y] for x, y in zip(flat[0::2], flat[1::2])]
                entries.append({"transcription": transcribed(region), "points": points})
            found.append(f"det/images/{split}/{path.name}\t{json.dumps(entries, ensure_ascii=False)}\n")

            for number, crop in _crops(record, [extent(region) for region in regions]):
                member = f"rec/crops/{split}/{contents.own_stem(record)}_{number}.jpg"
                archive.writestr(member, crop)
                read.append(f"{member}\t{one_line(transcribed(regions[number - 1]))}\n")
    archive.writestr("det/det_gt.txt", "".join(found))
    archive.writestr("rec/rec_gt.txt", "".join(read))


def _crops(
    record: ImageRecord, extents: list[tuple[float, float, float, float]]
) -> Iterator[tuple[int, bytes]]:
    """The part of the picture under each region that is on it, with the region's number from 1."""
    try:
        with Image.open(file_if_there(record.path) or record.path) as opened:
            picture = upright(opened).convert("RGB")
    except UNREADABLE:
        note_missing(f"text crops of {Path(record.path).name}")
        return
    for number, (x, y, width, height) in enumerate(extents, start=1):
        left, top = max(0, int(x)), max(0, int(y))
        right, bottom = min(picture.width, int(x + width)), min(picture.height, int(y + height))
        if left < right and top < bottom:
            crop = BytesIO()
            picture.crop((left, top, right, bottom)).save(crop, format="JPEG", quality=95)
            yield number, crop.getvalue()
