"""DOTA: oriented bounding boxes as ``x1 y1 x2 y2 x3 y3 x4 y4 label difficult``.

Each image gets ``labelTxt/<stem>.txt`` with one row per oriented box, its
four corners in pixels and its class name, and the image is written under
``images/<split>/``.

The last number of a row marks a hard object. It is the class's true/false
attribute ``difficult``: for a class without one, rows are written as 0.
"""

from __future__ import annotations

from zipfile import ZipFile

from visiofirm.core.fields import load_values
from visiofirm.core.geometry import rotated_corners
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.pictures import with_pictures
from visiofirm.services.exports.text import one_token

DIFFICULT = "difficult"


def write_images(contents: Contents, archive: ZipFile) -> None:
    for split, records in contents.splits.items():
        for record in with_pictures(archive, f"images/{split}", records, contents.own_name):
            lines = [_line(a) for a in contents.of(record) if a.kind is AnnotationKind.OBBOX]
            archive.writestr(f"labelTxt/{contents.own_stem(record)}.txt", "".join(lines))


def _line(annotation: Annotation) -> str:
    corners = " ".join(repr(float(value)) for value in rotated_corners(annotation))
    difficult = load_values(annotation.attributes).get(DIFFICULT) is True
    return f"{corners} {one_token(annotation.label)} {int(difficult)}\n"
