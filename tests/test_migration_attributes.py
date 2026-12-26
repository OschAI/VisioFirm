"""The attributes migration, up and down, on a database of its own, with data.

SQLite in a file; PostgreSQL in a throwaway database beside the suite's when
``VISIOFIRM_DATABASE_URL`` points there. Existing rows keep their data and get
an empty attribute schema; the three new geometry kinds survive an upgrade and
are removed going back down, leaving rows 1.6's schema can hold intact.
"""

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

BEFORE = "0014_annotation_tasks"
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_attrs_{os.getpid()}"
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
    conn.execute(
        sa.text(
            "INSERT INTO users (id, username, email, password_hash, first_name, last_name, company, created_at) "
            "VALUES (1, 'u', 'u@test.local', 'x', 'U', 'U', '', :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO organisation (id, name, slug, personal, created_at) VALUES (1, 'o', 'o', false, :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO project (id, folder, name, org_id, description, setup_type, labeling_guide, "
            "visibility, created_at) VALUES (1, 'p1', 'p1', 1, '', 'Multi-task', '', 'organisation', :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO project_task (id, project_id, key, type_key, type_version, name, config, position) "
            "VALUES (1, 1, 'pose', 'keypoints', 1, 'Pose', '{}', 0)"
        )
    )
    conn.execute(
        sa.text("INSERT INTO image (id, project_id, path, width, height) VALUES (1, 1, '/i1.jpg', 64, 48)")
    )
    for position, label in enumerate(("person", "car")):
        conn.execute(
            sa.text(
                "INSERT INTO project_class (project_id, task_id, name, position) VALUES (1, 1, :n, :pos)"
            ),
            {"n": label, "pos": position},
        )
    conn.execute(
        sa.text(
            "INSERT INTO annotation (image_id, kind, label, x, y, width, height, rotation, task_id, created_at) "
            "VALUES (1, 'rect', 'car', 1, 2, 3, 4, 0, 1, :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO annotation_set (id, image_id, owner_id, status, created_at, updated_at) "
            "VALUES (1, 1, 1, 'draft', :now, :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO set_annotation (set_id, kind, label, x, y, width, height, rotation, task_id, created_at) "
            "VALUES (1, 'rect', 'car', 5, 6, 7, 8, 0, 1, :now)"
        ),
        {"now": NOW},
    )


def _rows(conn: sa.Connection, sql: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sa.text(sql))]


def test_attributes_upgrade_and_downgrade_keep_data(engine: sa.Engine) -> None:
    _migrate(engine, BEFORE)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert _rows(conn, "SELECT name, attributes, skeleton FROM project_class ORDER BY id") == [
            ("person", "[]", None),
            ("car", "[]", None),
        ]
        assert _rows(conn, "SELECT kind, attributes FROM annotation ORDER BY id") == [("rect", None)]
        assert _rows(conn, "SELECT kind, attributes FROM set_annotation ORDER BY id") == [("rect", None)]

    # Values and the three new kinds fit.
    with engine.begin() as conn:
        conn.execute(
            sa.text("UPDATE project_class SET attributes = :a, skeleton = :s WHERE name = 'person'"),
            {
                "a": '[{"key":"occluded","type":"bool"}]',
                "s": '{"name":"P","points":[{"name":"a"}],"edges":[],"flip":[]}',
            },
        )
        conn.execute(
            sa.text(
                "INSERT INTO annotation (image_id, kind, label, rotation, task_id, geometry, attributes, created_at) "
                "VALUES (1, 'keypoints', 'person', 0, 1, :g, :a, :now), "
                "(1, 'polyline', 'car', 0, 1, :p, NULL, :now), (1, 'point', 'car', 0, 1, :x, NULL, :now)"
            ),
            {
                "g": '{"points":[[1,2,2]]}',
                "p": '{"points":[[1,2],[3,4]]}',
                "x": '{"x":5,"y":6}',
                "a": '{"occluded":true}',
                "now": NOW,
            },
        )

    _migrate(engine, BEFORE, down=True)
    with engine.connect() as conn:
        columns = {c["name"] for c in sa.inspect(conn).get_columns("annotation")}
        assert "attributes" not in columns
        assert "skeleton" not in {c["name"] for c in sa.inspect(conn).get_columns("project_class")}
        # The old row survives; the new-kind rows could not exist in 0014.
        assert _rows(conn, "SELECT image_id, kind, label, x FROM annotation ORDER BY id") == [
            (1, "rect", "car", 1.0)
        ]
        assert _rows(conn, "SELECT label FROM set_annotation") == [("car",)]
        assert _rows(conn, "SELECT name, position FROM project_class ORDER BY id") == [
            ("person", 0),
            ("car", 1),
        ]

    # Up again, as an operator retrying an upgrade would.
    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert _rows(conn, "SELECT name, attributes FROM project_class ORDER BY id") == [
            ("person", "[]"),
            ("car", "[]"),
        ]
