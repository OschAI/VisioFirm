"""The tasks migration, up and down, on a database of its own.

SQLite in a file; PostgreSQL in a throwaway database beside the suite's when
``VISIOFIRM_DATABASE_URL`` points there. Every 1.6 project gets its preset's
one task, its classes and annotations filed under it, and going back down
leaves the 1.6 schema with nothing lost that it could hold.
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

BEFORE = "0013_team_workflow"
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
    name = f"vf_migration_{os.getpid()}"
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
    """Two 1.6 projects: a Bounding Box one with a set, and a Classification one."""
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
    for project_id, setup in ((1, "Bounding Box"), (2, "Classification")):
        conn.execute(
            sa.text(
                "INSERT INTO project (id, folder, name, org_id, description, setup_type, labeling_guide, "
                "visibility, created_at) VALUES (:id, :f, :f, 1, '', :setup, '', 'organisation', :now)"
            ),
            {"id": project_id, "f": f"p{project_id}", "setup": setup, "now": NOW},
        )
        conn.execute(
            sa.text("INSERT INTO image (id, project_id, path, width, height) VALUES (:id, :id, :p, 64, 48)"),
            {"id": project_id, "p": f"/i{project_id}.jpg"},
        )
        for position, label in enumerate(("car", "bus")):
            conn.execute(
                sa.text("INSERT INTO project_class (project_id, name, position) VALUES (:p, :n, :pos)"),
                {"p": project_id, "n": label, "pos": position},
            )
    conn.execute(
        sa.text(
            "INSERT INTO annotation (image_id, kind, label, x, y, width, height, rotation, created_at) "
            "VALUES (1, 'rect', 'car', 1, 2, 3, 4, 0, :now), (2, 'classification', 'bus', NULL, NULL, NULL, NULL, 0, :now)"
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
            "INSERT INTO set_annotation (set_id, kind, label, x, y, width, height, rotation, created_at) "
            "VALUES (1, 'rect', 'bus', 5, 6, 7, 8, 0, :now)"
        ),
        {"now": NOW},
    )


def _rows(conn: sa.Connection, sql: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sa.text(sql))]


def test_every_project_gets_its_presets_task_and_going_back_loses_nothing(engine: sa.Engine) -> None:
    _migrate(engine, BEFORE)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        tasks = _rows(
            conn, "SELECT project_id, id, key, type_key, name FROM project_task ORDER BY project_id"
        )
        assert [(p, k, t, n) for p, _, k, t, n in tasks] == [
            (1, "box", "box", "Box"),
            (2, "classification", "classification", "Image classification"),
        ]
        task_of = {project: task for project, task, *_ in tasks}
        assert _rows(conn, "SELECT project_id, task_id FROM project_class ORDER BY id") == [
            (1, task_of[1]),
            (1, task_of[1]),
            (2, task_of[2]),
            (2, task_of[2]),
        ]
        assert _rows(conn, "SELECT image_id, task_id, kind, geometry FROM annotation ORDER BY id") == [
            (1, task_of[1], "rect", None),
            (2, task_of[2], "classification", None),
        ]
        assert _rows(conn, "SELECT task_id FROM set_annotation") == [(task_of[1],)]

    # What 2.0 adds that 1.6 cannot hold: another type's geometry, a class name in two tasks.
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO project_task (project_id, key, type_key, type_version, name, config, position) "
                "VALUES (1, 'signs', 'point', 1, 'Signs', '{}', 1)"
            )
        )
        signs = conn.execute(sa.text("SELECT id FROM project_task WHERE key = 'signs'")).scalar_one()
        conn.execute(
            sa.text(
                "INSERT INTO project_class (project_id, task_id, name, position) VALUES (1, :t, 'car', 0)"
            ),
            {"t": signs},
        )
        conn.execute(
            sa.text(
                "INSERT INTO annotation (image_id, task_id, kind, label, rotation, geometry, created_at) "
                "VALUES (1, :t, 'geometry', 'car', 0, '{\"x\": 1, \"y\": 2}', :now)"
            ),
            {"t": signs, "now": NOW},
        )

    _migrate(engine, BEFORE, down=True)
    with engine.connect() as conn:
        assert "project_task" not in sa.inspect(conn).get_table_names()
        assert _rows(conn, "SELECT project_id, name FROM project_class ORDER BY id") == [
            (1, "car"),
            (1, "bus"),
            (2, "car"),
            (2, "bus"),
        ]
        assert _rows(conn, "SELECT image_id, kind, label, x FROM annotation ORDER BY id") == [
            (1, "rect", "car", 1.0),
            (2, "classification", "bus", None),
        ]
        assert _rows(conn, "SELECT label FROM set_annotation") == [("bus",)]
        assert "task_id" not in {c["name"] for c in sa.inspect(conn).get_columns("annotation")}

    # And up again, as an operator retrying an upgrade would.
    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert len(_rows(conn, "SELECT id FROM project_task")) == 2
