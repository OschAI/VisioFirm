"""Class hotkeys, the save log and guide versions: the migration up and down with data, on both databases."""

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
_TEXT = next(VERSIONS.glob("*_keyboard.py")).read_text(encoding="utf-8")
DOWN = re.search(r'down_revision = "([^"]+)"', _TEXT).group(1)  # type: ignore[union-attr]
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration-keyboard.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_keyboard_{os.getpid()}"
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
        "INSERT INTO users (id, username, email, password_hash, first_name, last_name, company, created_at) "
        "VALUES (1, 'u', 'u@test.local', 'x', 'U', 'U', '', :now)",
        "INSERT INTO organisation (id, name, slug, personal, created_at) VALUES (1, 'o', 'o', false, :now)",
        # Never written, written before versions, and versioned by a plugin: up to date and since changed.
        *(
            "INSERT INTO project (id, folder, name, org_id, description, setup_type, labeling_guide, visibility, "
            f"created_at) VALUES ({id_}, 'p{id_}', 'p{id_}', 1, '', 'Bounding Box', '{guide}', 'organisation', :now)"
            for id_, guide in ((1, ""), (2, "Old rules"), (3, "Same"), (4, "Newer"))
        ),
        "INSERT INTO guide_version (project_id, version, body, created_at) "
        "VALUES (3, 1, 'First', :now), (3, 2, 'Same', :now), (4, 1, 'Older', :now)",
        "INSERT INTO project_task (id, project_id, key, type_key, type_version, name, config, position) "
        "VALUES (1, 1, 'box', 'box', 1, 'Box', '{}', 0)",
        "INSERT INTO project_class (id, project_id, task_id, name, position, attributes) "
        "VALUES (1, 1, 1, 'car', 0, '[]'), (2, 1, 1, 'dog', 1, '[]')",
        "INSERT INTO image (id, project_id, path, width, height) VALUES (1, 1, '/k/a.jpg', 64, 48)",
        "INSERT INTO annotation_set (id, image_id, owner_id, status, created_at, updated_at) "
        "VALUES (1, 1, 1, 'draft', :now, :now)",
    ):
        conn.execute(sa.text(statement), {"now": NOW})


def _rows(conn: sa.Connection, sql: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sa.text(sql))]


def test_keyboard_migration_up_down_with_data(engine: sa.Engine) -> None:
    _migrate(engine, DOWN)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert _rows(conn, "SELECT name, hotkey FROM project_class ORDER BY id") == [
            ("car", None),
            ("dog", None),
        ]
        # Each guide has its text as its newest version, and one that had it already is left alone.
        assert _rows(
            conn, "SELECT project_id, version, body FROM guide_version ORDER BY project_id, version"
        ) == [
            (2, 1, "Old rules"),
            (3, 1, "First"),
            (3, 2, "Same"),
            (4, 1, "Older"),
            (4, 2, "Newer"),
        ]
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE project_class SET hotkey = 'shift+3' WHERE id = 1"))
        for set_id in ("NULL", "1"):
            conn.execute(
                sa.text(
                    "INSERT INTO annotation_save (image_id, set_id, user_id, origin, action, objects, created_at) "
                    f"VALUES (1, {set_id}, 1, 'human', 'draft', 3, :now)"
                ),
                {"now": NOW},
            )
    with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO annotation_save (image_id, action, objects, created_at) VALUES (1, 'lost', 0, :now)"
            ),
            {"now": NOW},
        )
    # A set takes its saves with it; the final annotation's stay.
    with engine.begin() as conn:
        conn.execute(sa.text("DELETE FROM annotation_set WHERE id = 1"))
    with engine.connect() as conn:
        assert _rows(conn, "SELECT set_id, action FROM annotation_save") == [(None, "draft")]

    _migrate(engine, DOWN, down=True)
    with engine.connect() as conn:
        assert "annotation_save" not in sa.inspect(conn).get_table_names()
        assert "hotkey" not in {c["name"] for c in sa.inspect(conn).get_columns("project_class")}
        assert _rows(conn, "SELECT id, name FROM project_class ORDER BY id") == [(1, "car"), (2, "dog")]
        assert _rows(conn, "SELECT COUNT(*) FROM guide_version") == [(5,)]

    # Up again: no guide is versioned twice.
    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert _rows(conn, "SELECT COUNT(*) FROM guide_version") == [(5,)]
