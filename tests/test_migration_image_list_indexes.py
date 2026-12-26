"""The indexes of the image list, up and down with data, on a database of its own (SQLite and PostgreSQL)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from visiofirm.db.engine import create, get_engine
from visiofirm.db.schema import _config
from visiofirm.db.tables import metadata

BEFORE = "0028_saved_addresses"
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"
BY_IMAGE = "SELECT * FROM annotation a WHERE a.image_id = 5 AND a.task_id IN (3, 4) AND a.label = 'car'"
BY_TASK = "SELECT image_id, min(confidence) FROM annotation WHERE task_id = 3 GROUP BY image_id"

OF_IMAGES = "SELECT count(*) FROM image WHERE project_id = 1 AND agreement > 0.5"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration-image-list.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_image_list_{os.getpid()}"
    with main.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
    own = create(main.url.set(database=name).render_as_string(hide_password=False))
    yield own
    own.dispose()
    with main.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")


def _migrate(engine: sa.Engine, revision: str, *, down: bool = False) -> None:
    config = _config()
    config.attributes["connection"] = engine
    (command.downgrade if down else command.upgrade)(config, revision)


def _seed(conn: sa.Connection) -> None:
    for statement in (
        "INSERT INTO organisation (id, name, slug, personal, created_at) VALUES (1, 'o', 'o', false, :now)",
        "INSERT INTO project (id, folder, name, org_id, description, setup_type, labeling_guide, visibility, "
        "created_at) VALUES (1, 'p', 'P', 1, '', 'Bounding Box', '', 'organisation', :now)",
        "INSERT INTO project_task (id, project_id, key, name, type_key, type_version, config, position) "
        "VALUES (1, 1, 'boxes', 'Boxes', 'bounding_box', 1, '{}', 0)",
        "INSERT INTO image (id, project_id, path, width, height) "
        "VALUES (1, 1, 'a.png', 4, 4), (2, 1, 'b.png', 4, 4)",
        "INSERT INTO annotation (id, image_id, task_id, kind, label, rotation, confidence, created_at) "
        "VALUES (1, 1, 1, 'rect', 'car', 0, NULL, :now), (2, 1, 1, 'rect', 'car', 0, 0.5, :now), "
        "(3, 2, 1, 'rect', 'van', 0, 0.25, :now)",
        "INSERT INTO annotation_flag (id, project_id, image_id, reason, created_at) VALUES (1, 1, 2, 'r', :now)",
    ):
        conn.execute(sa.text(statement), {"now": NOW} if ":now" in statement else {})


def _indexes(conn: sa.Connection) -> dict[str, list[str | None]]:
    inspector = sa.inspect(conn)
    names = ("ix_annotation_image", "ix_annotation_task", "ix_annotation_flag_image")
    return {
        str(index["name"]): index["column_names"]
        for table in ("annotation", "annotation_flag")
        for index in inspector.get_indexes(table)
        if index["name"] in names
    }


def _stored(conn: sa.Connection) -> list[tuple[object, ...]]:
    kept = "SELECT id, image_id, label, confidence FROM annotation ORDER BY id"
    flags = "SELECT id, image_id, reason FROM annotation_flag"
    return [tuple(row) for sql in (kept, flags) for row in conn.execute(sa.text(sql))]


def test_the_indexes_come_and_go_and_the_data_stays(engine: sa.Engine) -> None:
    _migrate(engine, BEFORE)
    with engine.begin() as conn:
        _seed(conn)
        before = _stored(conn)
        assert _indexes(conn) == {"ix_annotation_image": ["image_id"]}

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert _indexes(conn) == {
            "ix_annotation_image": ["image_id", "task_id", "confidence"],
            "ix_annotation_task": ["task_id", "image_id", "confidence"],
            "ix_annotation_flag_image": ["image_id"],
        }
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert _stored(conn) == before

    _migrate(engine, BEFORE, down=True)
    with engine.connect() as conn:
        assert _indexes(conn) == {"ix_annotation_image": ["image_id"]}
        assert _stored(conn) == before

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert _stored(conn) == before


def test_sqlite_takes_the_index_that_reads_least(engine: sa.Engine) -> None:
    """Without statistics it chooses by the order the indexes were made in: by label it would read a whole class,
    and by time the images in no order.
    """
    if engine.dialect.name != "sqlite":
        pytest.skip("PostgreSQL chooses by its statistics")
    _migrate(engine, "head")
    with engine.connect() as conn:
        plans = [
            str(conn.exec_driver_sql(f"EXPLAIN QUERY PLAN {query}").all())
            for query in (BY_IMAGE, BY_TASK, OF_IMAGES)
        ]
    assert "ix_annotation_image (image_id=? AND task_id=?)" in plans[0]
    assert "COVERING INDEX ix_annotation_task (task_id=?)" in plans[1]
    assert "ix_image_project_id (project_id=?)" in plans[2]
