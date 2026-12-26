"""Semantic label maps, Pascal VOC style: an indexed PNG per image, whose pixels are numbers of classes.

``classes.json`` names each number, with its colour in the PNGs' palette.
"""

from __future__ import annotations

import json
from zipfile import ZipFile

from visiofirm.services import semantic
from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.pictures import with_pictures


def write_images(contents: Contents, archive: ZipFile) -> None:
    classes = list(contents.schemas)
    colours = semantic.palette()
    named = [
        {"id": number, "name": name, "color": colours[number * 3 : number * 3 + 3]}
        for number, name in enumerate(["unlabelled", *classes])
    ]
    archive.writestr("classes.json", json.dumps(named, indent=2))
    for split, records in contents.splits.items():
        for record in with_pictures(archive, f"{split}/images", records, contents.own_name):
            archive.writestr(
                f"{split}/labels/{contents.own_stem(record)}.png",
                semantic.to_png(contents.of(record), classes, record.height, record.width),
            )
