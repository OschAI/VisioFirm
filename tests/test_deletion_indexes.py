"""Deleting many images or videos finds what goes with each of them by an index, not by a look at every row."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from conftest import ensure_organisation

from visiofirm.db.engine import connection, is_sqlite
from visiofirm.db.tables import metadata

# Deleted by the thousand; of a person, a project or a task there goes one at a time, which may look at all rows.
MANY = {
    "image",
    "video",
    "frame",
    "annotation",
    "annotation_set",
    "image_comment",
    "video_track",
}
NAMING = [
    (table.name, key.parent.name)
    for table in metadata.sorted_tables
    for key in sorted(table.foreign_keys, key=str)
    if key.column.table.name in MANY
]


@pytest.mark.parametrize(("table", "column"), NAMING)
def test_rows_that_name_a_deleted_one_are_found_by_an_index(table: str, column: str) -> None:
    ensure_organisation()  # and with it the tables
    query = sa.text(f"SELECT 1 FROM {table} WHERE {column} = 1")
    with connection() as conn:
        if is_sqlite(conn):
            plan = [row[-1] for row in conn.execute(sa.text(f"EXPLAIN QUERY PLAN {query}"))]
            assert plan[0].startswith("SEARCH"), plan
            return
        first = [row["column_names"][0] for row in sa.inspect(conn).get_indexes(table)]
        first += [sa.inspect(conn).get_pk_constraint(table)["constrained_columns"][0]]
        assert column in first
