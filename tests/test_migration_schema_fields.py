"""The W14b migration, up and down, on a database of its own (SQLite and PostgreSQL)."""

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
_TEXT = next(VERSIONS.glob("*_schema_fields.py")).read_text(encoding="utf-8")
REVISION = re.search(r'revision = "([^"]+)"', _TEXT).group(1)  # type: ignore[union-attr]
DOWN = re.search(r'down_revision = "([^"]+)"', _TEXT).group(1)  # type: ignore[union-attr]
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"

NEW_TABLES = {
    "project_schema",
    "item_response",
    "timeline_item",
    "project_column",
    "column_value",
    "template",
}


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration-w14b.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_w14b_{os.getpid()}"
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
    for project_id, setup in ((1, "Bounding Box"), (2, "Video Detection")):
        conn.execute(
            sa.text(
                "INSERT INTO project (id, folder, name, org_id, description, setup_type, labeling_guide, "
                "visibility, created_at) VALUES (:id, :f, :f, 1, '', :setup, '', 'organisation', :now)"
            ),
            {"id": project_id, "f": f"w14b{project_id}", "setup": setup, "now": NOW},
        )
        conn.execute(
            sa.text(
                "INSERT INTO project_task (id, project_id, key, type_key, type_version, name, config, position) "
                "VALUES (:id, :id, 'box', 'box', 1, 'Box', '{}', 0)"
            ),
            {"id": project_id},
        )
        conn.execute(
            sa.text(
                "INSERT INTO image (id, project_id, path, width, height) VALUES (:id, :p, :path, 64, 48)"
            ),
            {"id": project_id, "p": project_id, "path": f"/w14b{project_id}/i.jpg"},
        )
        conn.execute(
            sa.text(
                "INSERT INTO project_class (project_id, task_id, name, position, attributes) "
                "VALUES (:p, :p, 'car', 0, '[]')"
            ),
            {"p": project_id},
        )
    conn.execute(
        sa.text(
            "INSERT INTO video (id, project_id, path, name, duration, fps, frame_count, width, height) "
            "VALUES (1, 2, '/w14b2/clip.mp4', 'clip.mp4', 6.0, 25.0, 150, 64, 48)"
        )
    )
    conn.execute(
        sa.text(
            "INSERT INTO annotation (image_id, task_id, kind, label, x, y, width, height, rotation, created_at) "
            "VALUES (1, 1, 'rect', 'car', 1, 2, 3, 4, 0, :now)"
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
            "INSERT INTO set_annotation (set_id, task_id, kind, label, x, y, width, height, rotation, created_at) "
            "VALUES (1, 1, 'rect', 'car', 5, 6, 7, 8, 0, :now)"
        ),
        {"now": NOW},
    )


def _rows(conn: sa.Connection, sql: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sa.text(sql))]


def test_schema_fields_migration_up_down_with_data(engine: sa.Engine) -> None:
    _migrate(engine, DOWN)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert NEW_TABLES <= set(sa.inspect(conn).get_table_names())
        assert {c["name"] for c in sa.inspect(conn).get_columns("image")} >= {"meta"}
        assert {c["name"] for c in sa.inspect(conn).get_columns("video")} >= {"meta"}
        # Existing rows get the default version and NULL metadata.
        assert _rows(conn, "SELECT id, schema_version FROM project ORDER BY id") == [(1, 1), (2, 1)]
        assert _rows(conn, "SELECT id, meta FROM image ORDER BY id") == [(1, None), (2, None)]
        assert _rows(conn, "SELECT id, meta FROM video") == [(1, None)]

    # Data in every new table, then down and back up.
    with engine.begin() as conn:
        tasks = dict(_rows(conn, "SELECT project_id, id FROM project_task"))
        conn.execute(
            sa.text(
                "INSERT INTO project_schema (project_id, version, document, note, created_by, created_at) "
                "VALUES (1, 2, :doc, 'test', 1, :now)"
            ),
            {"doc": '{"version": 2, "tasks": [], "fields": [], "columns": []}', "now": NOW},
        )
        conn.execute(sa.text("UPDATE project SET schema_version = 2 WHERE id = 1"))
        conn.execute(sa.text('UPDATE image SET meta = \'{"device": "TC52"}\' WHERE id = 1'))
        conn.execute(sa.text('UPDATE video SET meta = \'{"device": "TC52"}\' WHERE id = 1'))
        conn.execute(
            sa.text(
                'INSERT INTO item_response (image_id, video_id, set_id, "values", schema_version, origin, '
                "confidence, run_id, etag, created_at) VALUES "
                "(1, NULL, 0, '{\"pick_status\": \"P\"}', 2, 'human', NULL, NULL, 'e1', :now), "
                "(NULL, 1, 0, '{\"pick_status\": \"X\"}', 2, 'human', NULL, NULL, 'e2', :now)"
            ),
            {"now": NOW},
        )
        conn.execute(
            sa.text(
                'INSERT INTO timeline_item (video_id, task_id, kind, label, frame, end_frame, "values", '
                "schema_version, origin, created_at) VALUES "
                "(1, :task, 'event', 'car', 31, NULL, '{}', 2, 'human', :now), "
                "(1, :task, 'segment', 'car', 80, 98, '{}', 2, 'human', :now)"
            ),
            {"task": tasks[2], "now": NOW},
        )
        column_id = conn.execute(
            sa.text(
                "INSERT INTO project_column (project_id, key, name, source, format, position, sortable, "
                "filterable, show_in_grid, show_in_editor, created_at) VALUES "
                "(1, 'device', 'Device', '{\"type\": \"meta\", \"meta\": \"device\"}', 'text', 0, "
                "true, true, true, false, :now) RETURNING id"
            ),
            {"now": NOW},
        ).scalar_one()
        conn.execute(
            sa.text(
                "INSERT INTO column_value (column_id, image_id, video_id, num, text, updated_at) "
                "VALUES (:c, 1, NULL, NULL, 'TC52', :now), (:c, NULL, 1, NULL, 'TC52', :now)"
            ),
            {"c": column_id, "now": NOW},
        )
        conn.execute(
            sa.text(
                "INSERT INTO template (key, name, description, media, document, builtin, created_by, created_at) "
                "VALUES ('custom', 'Custom', '', 'image', '{}', false, 1, :now)"
            ),
            {"now": NOW},
        )

    _migrate(engine, DOWN, down=True)
    with engine.connect() as conn:
        tables = set(sa.inspect(conn).get_table_names())
        assert not (NEW_TABLES & tables)
        assert "schema_version" not in {c["name"] for c in sa.inspect(conn).get_columns("project")}
        assert "meta" not in {c["name"] for c in sa.inspect(conn).get_columns("image")}
        assert "meta" not in {c["name"] for c in sa.inspect(conn).get_columns("video")}
        # Existing data is untouched.
        assert _rows(conn, "SELECT image_id, kind, label, x FROM annotation ORDER BY id") == [
            (1, "rect", "car", 1.0)
        ]
        assert _rows(conn, "SELECT label FROM set_annotation") == [("car",)]
        assert _rows(conn, "SELECT project_id, name FROM project_class ORDER BY id") == [
            (1, "car"),
            (2, "car"),
        ]
        assert _rows(conn, "SELECT id, name FROM video") == [(1, "clip.mp4")]

    # And up again, as an operator retrying an upgrade would.
    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert NEW_TABLES <= set(sa.inspect(conn).get_table_names())
        assert _rows(conn, "SELECT COUNT(*) FROM project_schema") == [(0,)]
