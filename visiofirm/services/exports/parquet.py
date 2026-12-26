"""Parquet: one row per item. Needs the ``[parquet]`` extra (pyarrow)."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from io import BytesIO

from visiofirm.errors import ValidationFailed
from visiofirm.services.exports.project_records import ItemRecord

PARQUET_HINT = "pip install 'visiofirm[parquet]'"
Row = dict[str, object]


def encode_items(records: Sequence[ItemRecord]) -> bytes:
    """Geometry as a JSON string per object: one column type whatever each type's shape."""
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        raise ValidationFailed(f"Parquet export needs pyarrow: {PARQUET_HINT}") from None
    buffer = BytesIO()
    try:
        pq.write_table(pa.Table.from_pylist(_rows(records, (), ("geometry",))), buffer)
    except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError):
        # Optional nested fields (responses, columns, metadata, timeline) can have different shapes per row.
        flat = _rows(
            records, ("fields", "columns", "meta", "timeline"), ("geometry", "attributes", "text_meta")
        )
        buffer = BytesIO()
        pq.write_table(pa.Table.from_pylist(flat), buffer)
    return buffer.getvalue()


def _rows(records: Sequence[ItemRecord], of_item: Collection[str], of_object: Collection[str]) -> list[Row]:
    """The records, with these keys of an item and of its objects as JSON strings."""
    return [
        _flat(record, of_item) | {"objects": [_flat(item, of_object) for item in record["objects"]]}
        for record in records
    ]


def _flat(held: Mapping[str, object], keys: Collection[str]) -> Row:
    # The geometry is spaced as it always was; readers may compare it.
    return {
        key: json.dumps(value, separators=None if key == "geometry" else (",", ":"))
        if key in keys and value is not None
        else value
        for key, value in held.items()
    }
