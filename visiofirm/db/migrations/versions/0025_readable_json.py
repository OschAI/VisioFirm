"""Take out of stored values what PostgreSQL cannot read in JSON.

Revision ID: 0025_readable_json
Revises: 0024_deleted_projects

Attributes, item fields and metadata could hold a NUL character, half of a
surrogate pair, an infinite number or NaN. PostgreSQL then failed every filter
that read the row, even one on another project. They are refused now, also in
the defaults of a schema, which is checked whenever it is read; this removes such
characters from the values and schemas stored before, and empties such numbers
in the values. A text of nothing else becomes "?".
"""

from __future__ import annotations

import json
import math
import re

import sqlalchemy as sa
from alembic import op

revision = "0025_readable_json"
down_revision = "0024_deleted_projects"
branch_labels = None
depends_on = None

_SCHEMAS = (("project_class", "attributes"), ("project_schema", "document"), ("template", "document"))
_COLUMNS = (
    ("annotation", "attributes"),
    ("set_annotation", "attributes"),
    ("video_track", "attributes"),
    ("item_response", "values"),
    ("timeline_item", "values"),
    ("image", "meta"),
    ("video", "meta"),
    *_SCHEMAS,
)
# How json.dumps writes them; the second also begins characters that are fine.
_SIGNS = (r"\u0000", r"\ud", "Infinity", "NaN")


def _readable(value: object, *, schema: bool = False) -> object:
    if isinstance(value, str):
        clean = re.sub("[\0\ud800-\udfff]", "", value)
        # An option, a default or a value left blank would no longer be valid, nor match the others.
        return clean if clean.strip() or clean == value else "?"
    if isinstance(value, float) and not math.isfinite(value):
        return value if schema else None  # no filter reads a schema
    if isinstance(value, list):
        kept: list[object] = []
        for item in value:
            clean = _readable(item, schema=schema)
            # A field's options must differ.
            if schema and isinstance(item, str) and clean != item and clean in [*value, *kept]:
                continue
            kept.append(clean)
        return kept
    if isinstance(value, dict):
        # Of two keys that become the same, the one that was clean comes last and stays.
        keys = sorted(value, key=lambda key: _readable(key) == key)
        found = {_readable(key): _readable(value[key], schema=schema) for key in keys}
        if schema and value.get("pattern"):
            # No filter reads a pattern, and without the characters it may not compile or fit the default.
            found["pattern"] = value["pattern"]
            if found.get("default") != value.get("default"):
                del found["default"]
        return found
    return value


def upgrade() -> None:
    conn = op.get_bind()
    for name, column in _COLUMNS:
        table = sa.table(name, sa.column("id", sa.Integer), sa.column(column, sa.Text))
        stored = table.c[column]
        suspect = sa.or_(*(stored.contains(sign, autoescape=True) for sign in _SIGNS))
        for row_id, text in conn.execute(sa.select(table.c.id, stored).where(suspect)).all():
            try:
                value = json.loads(text)
            except json.JSONDecodeError:  # reads as empty
                continue
            if (readable := _readable(value, schema=(name, column) in _SCHEMAS)) != value:
                clean = json.dumps(readable, separators=(",", ":"), sort_keys=True)
                conn.execute(sa.update(table).where(table.c.id == row_id).values({column: clean}))


def downgrade() -> None:
    """Nothing to put back: the values are readable by every version."""
