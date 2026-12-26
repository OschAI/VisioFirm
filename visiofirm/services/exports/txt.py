"""The text of each picture as a plain file, its lines in reading order."""

from __future__ import annotations

from zipfile import ZipFile

from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.text_regions import in_order, transcribed


def write_images(contents: Contents, archive: ZipFile) -> None:
    for split, records in contents.splits.items():
        for record in records:
            text = "".join(f"{transcribed(region)}\n" for region in in_order(contents.of(record)))
            archive.writestr(f"{split}/{contents.own_stem(record)}.txt", text)
