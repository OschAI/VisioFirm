"""The W8 analytics migration, up and down, on a database of its own (SQLite and PostgreSQL)."""

from __future__ import annotations

import os
import re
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

VERSIONS = Path(__file__).resolve().parents[1] / "visiofirm" / "db" / "migrations" / "versions"
_TEXT = next(VERSIONS.glob("*_analytics.py")).read_text(encoding="utf-8")
REVISION = re.search(r'revision = "([^"]+)"', _TEXT).group(1)  # type: ignore[union-attr]
DOWN = re.search(r'down_revision = "([^"]+)"', _TEXT).group(1)  # type: ignore[union-attr]
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"
EARLIER = "2026-01-01 10:00:00+00:00"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration-w8.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_w8_{os.getpid()}"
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
            "visibility, created_at) VALUES (1, 'w8', 'w8', 1, '', 'Bounding Box', '', 'organisation', :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO project_task (id, project_id, key, type_key, type_version, name, config, position) "
            "VALUES (1, 1, 'box', 'box', 1, 'Box', '{}', 0)"
        )
    )
    for image_id in (1, 2):
        conn.execute(
            sa.text("INSERT INTO image (id, project_id, path, width, height) VALUES (:id, 1, :path, 64, 48)"),
            {"id": image_id, "path": f"/w8/i{image_id}.jpg"},
        )
    conn.execute(
        sa.text(
            "INSERT INTO annotation (image_id, task_id, kind, label, x, y, width, height, rotation, created_at, "
            "updated_at) VALUES (1, 1, 'rect', 'car', 1, 2, 3, 4, 0, :now, :later)"
        ),
        {"now": EARLIER, "later": NOW},
    )
    # The second image was approved, with no annotation of its own.
    conn.execute(
        sa.text("UPDATE image SET reviewed_at = :now, reviewed_by = 1 WHERE id = 2"), {"now": EARLIER}
    )


def _rows(conn: sa.Connection, sql: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sa.text(sql))]


def test_analytics_migration_up_down_with_data(engine: sa.Engine) -> None:
    _migrate(engine, DOWN)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert "annotation_time" in sa.inspect(conn).get_table_names()
        image_columns = {c["name"] for c in sa.inspect(conn).get_columns("image")}
        assert {"updated_at", "split"} <= image_columns
        assert "ix_image_updated_at" in {i["name"] for i in sa.inspect(conn).get_indexes("image")}
        # Backfill: annotated image gets its last annotation change; reviewed image its approval.
        updated = dict(_rows(conn, "SELECT id, updated_at FROM image ORDER BY id"))
        assert updated[1] is not None and updated[2] is not None
        assert _rows(conn, "SELECT id, split FROM image ORDER BY id") == [(1, None), (2, None)]

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO annotation_time (project_id, image_id, user_id, seconds, started_at) "
                "VALUES (1, 1, 1, 12.5, :now), (1, 2, 1, 3.0, :now)"
            ),
            {"now": NOW},
        )
        conn.execute(sa.text("UPDATE image SET split = 'val' WHERE id = 1"))

    _migrate(engine, DOWN, down=True)
    with engine.connect() as conn:
        tables = set(sa.inspect(conn).get_table_names())
        assert "annotation_time" not in tables
        image_columns = {c["name"] for c in sa.inspect(conn).get_columns("image")}
        assert "updated_at" not in image_columns and "split" not in image_columns
        assert "ix_image_updated_at" not in {i["name"] for i in sa.inspect(conn).get_indexes("image")}
        # Existing data is untouched.
        assert _rows(conn, "SELECT image_id, kind, label, x FROM annotation ORDER BY id") == [
            (1, "rect", "car", 1.0)
        ]
        assert _rows(conn, "SELECT id, reviewed_by FROM image ORDER BY id") == [(1, None), (2, 1)]
        assert _rows(conn, "SELECT id, name FROM project") == [(1, "w8")]

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert "annotation_time" in sa.inspect(conn).get_table_names()
        assert _rows(conn, "SELECT COUNT(*) FROM annotation_time") == [(0,)]
