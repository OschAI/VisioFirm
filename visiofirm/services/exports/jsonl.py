"""JSON Lines: one record per line."""

from __future__ import annotations

import json
from collections.abc import Iterable
from zipfile import ZipFile

from visiofirm.services.exports.contents import Contents
from visiofirm.services.exports.project_records import ItemRecord
from visiofirm.services.exports.text_regions import in_order, region_record


def write_texts(contents: Contents, archive: ZipFile) -> None:
    """Every text region."""
    lines = [
        json.dumps(region_record(split, record, region), ensure_ascii=False) + "\n"
        for split, records in contents.splits.items()
        for record in records
        for region in in_order(contents.of(record))
    ]
    archive.writestr("ocr.jsonl", "".join(lines))


def encode_items(records: Iterable[ItemRecord]) -> bytes:
    """Geometry nested as JSON objects: the file is read line by line, not as a table."""
    return "".join(json.dumps(record, separators=(",", ":")) + "\n" for record in records).encode()
