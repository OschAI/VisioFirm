"""ICDAR: `<image stem>.txt` beside each picture as CVAT lays it out, a line per region with its text last."""

from __future__ import annotations

from zipfile import ZipFile

from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.pictures import with_pictures
from visiofirm.services.exports.text_regions import in_order, one_line, quad, transcribed


def write_2013(contents: Contents, archive: ZipFile) -> None:
    """Localisation and word recognition: the corners separated by spaces."""
    _write(contents, archive, " ")


def write_2015(contents: Contents, archive: ZipFile) -> None:
    """Incidental scene text: the corners separated by commas."""
    _write(contents, archive, ",")


def _write(contents: Contents, archive: ZipFile, between: str) -> None:
    for split, records in contents.splits.items():
        for record in with_pictures(archive, split, records, contents.own_name):
            lines = [
                between.join([*(f"{v:.2f}" for v in quad(a)), one_line(transcribed(a))])
                for a in in_order(contents.of(record))
            ]
            archive.writestr(f"{split}/{contents.own_stem(record)}.txt", "\n".join(lines))
