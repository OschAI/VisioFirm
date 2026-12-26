"""What each run wrote: the migration up and down with data, on both databases."""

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
_TEXT = next(VERSIONS.glob("*_run_predictions.py")).read_text(encoding="utf-8")
DOWN = re.search(r'down_revision = "([^"]+)"', _TEXT).group(1)  # type: ignore[union-attr]
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration-run-predictions.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_run_predictions_{os.getpid()}"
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
    box = "INSERT INTO annotation (id, image_id, task_id, kind, label, x, y, width, height, rotation, created_at"
    for statement in (
        "INSERT INTO users (id, username, email, password_hash, first_name, last_name, company, created_at) "
        "VALUES (1, 'u', 'u@test.local', 'x', 'U', 'U', '', :now)",
        "INSERT INTO organisation (id, name, slug, personal, created_at) VALUES (1, 'o', 'o', false, :now)",
        "INSERT INTO project (id, folder, name, org_id, description, setup_type, labeling_guide, visibility, "
        "created_at) VALUES (1, 'p', 'p', 1, '', 'Bounding Box', '', 'organisation', :now)",
        "INSERT INTO project_task (id, project_id, key, type_key, type_version, name, config, position) "
        "VALUES (1, 1, 'box', 'box', 1, 'Box', '{}', 0)",
        "INSERT INTO image (id, project_id, path, width, height) VALUES (1, 1, '/k/a.jpg', 64, 48)",
        "INSERT INTO prediction_run (id, project_id, kind, model, parameters, created_at) "
        "VALUES ('r1', 1, 'detect', 'm', '{}', :now)",
        # Pending, accepted, pending from before runs, and pending of a run that is gone.
        f"{box}, confidence, run_id) VALUES (1, 1, 1, 'rect', 'car', 1, 2, 3, 4, 5, :now, 0.5, 'r1')",
        f"{box}, confidence, run_id) VALUES (2, 1, 1, 'rect', 'car', 1, 2, 3, 4, 0, :now, NULL, 'r1')",
        f"{box}, confidence, run_id) VALUES (3, 1, 1, 'rect', 'car', 1, 2, 3, 4, 0, :now, 0.5, NULL)",
        f"{box}, confidence, run_id) VALUES (4, 1, 1, 'rect', 'car', 1, 2, 3, 4, 0, :now, 0.5, 'gone')",
    ):
        conn.execute(sa.text(statement), {"now": NOW})


def _rows(conn: sa.Connection, sql: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sa.text(sql))]


def test_run_predictions_migration_up_down_with_data(engine: sa.Engine) -> None:
    _migrate(engine, DOWN)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    copied = "SELECT run_id, image_id, task_id, kind, label, confidence, x, y, width, height, rotation FROM run_prediction"
    expected = [("r1", 1, 1, "rect", "car", 0.5, 1.0, 2.0, 3.0, 4.0, 5.0)]
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert _rows(conn, copied) == expected
    # It goes with its image, and an annotation leaves it alone.
    with engine.begin() as conn:
        conn.execute(sa.text("DELETE FROM annotation WHERE id = 1"))
        assert _rows(conn, copied) == expected
        conn.execute(sa.text("DELETE FROM image WHERE id = 1"))
        assert _rows(conn, copied) == []

    _migrate(engine, DOWN, down=True)
    with engine.connect() as conn:
        assert "run_prediction" not in sa.inspect(conn).get_table_names()
        assert _rows(conn, "SELECT id FROM prediction_run") == [("r1",)]
    _migrate(engine, "head")
