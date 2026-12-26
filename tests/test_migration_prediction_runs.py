"""The W9 migration, up and down, with data, on SQLite and PostgreSQL."""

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
_TEXT = next(VERSIONS.glob("*_prediction_runs.py")).read_text(encoding="utf-8")
DOWN = re.search(r'down_revision = "([^"]+)"', _TEXT).group(1)  # type: ignore[union-attr]
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"

NEW_TABLES = {"prediction_run", "evaluation"}


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration-w9.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_w9_{os.getpid()}"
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
            "visibility, created_at, schema_version) VALUES (1, 'w9', 'w9', 1, '', 'Bounding Box', '', "
            "'organisation', :now, 1)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO project_task (id, project_id, key, type_key, type_version, name, config, position) "
            "VALUES (1, 1, 'box', 'box', 1, 'Box', '{}', 0)"
        )
    )
    conn.execute(
        sa.text("INSERT INTO image (id, project_id, path, width, height) VALUES (1, 1, '/w9/i.jpg', 64, 48)")
    )
    conn.execute(
        sa.text(
            "INSERT INTO project_class (project_id, task_id, name, position, attributes) "
            "VALUES (1, 1, 'car', 0, '[]')"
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
            "INSERT INTO annotation (image_id, task_id, kind, label, x, y, width, height, rotation, confidence, "
            "origin, created_at) VALUES (1, 1, 'rect', 'car', 5, 6, 3, 4, 0, 0.9, 'model:yolo', :now)"
        ),
        {"now": NOW},
    )


def _rows(conn: sa.Connection, sql: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sa.text(sql))]


def test_prediction_runs_migration_up_down_with_data(engine: sa.Engine) -> None:
    _migrate(engine, DOWN)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert NEW_TABLES <= set(sa.inspect(conn).get_table_names())
        assert {c["name"] for c in sa.inspect(conn).get_columns("annotation")} >= {"run_id"}
        assert _rows(conn, "SELECT id, run_id FROM annotation ORDER BY id") == [(1, None), (2, None)]

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO prediction_run (id, project_id, task_id, kind, model, version, parameters, origin, "
                "created_by, created_at, image_count, prediction_count, by_class) VALUES "
                "('run-1', 1, 1, 'preannotate', 'yolo11n', 'v1', '{\"box_threshold\": 0.25}', 'model:yolo', 1, "
                ":now, 1, 1, '{\"car\": 1}')"
            ),
            {"now": NOW},
        )
        conn.execute(sa.text("UPDATE annotation SET run_id = 'run-1' WHERE id = 2"))
        conn.execute(
            sa.text(
                "INSERT INTO evaluation (project_id, run_id, baseline_run_id, task_id, parameters, result, "
                "baseline_result, created_by, created_at) VALUES "
                '(1, \'run-1\', NULL, 1, \'{"iou_threshold": 0.5}\', \'{"run_id": "run-1", "tasks": []}\', '
                "NULL, 1, :now)"
            ),
            {"now": NOW},
        )

    _migrate(engine, DOWN, down=True)
    with engine.connect() as conn:
        assert not (NEW_TABLES & set(sa.inspect(conn).get_table_names()))
        assert "run_id" not in {c["name"] for c in sa.inspect(conn).get_columns("annotation")}
        assert _rows(conn, "SELECT id, label, confidence FROM annotation ORDER BY id") == [
            (1, "car", None),
            (2, "car", 0.9),
        ]

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
