"""The OCR migration: annotation text, reading order and metadata up and down with data.

SQLite in a file; PostgreSQL in a throwaway database beside the suite's when
``VISIOFIRM_DATABASE_URL`` points there. Existing rows keep their data with
the new columns NULL; OCR rows round-trip; going back removes only the new
columns.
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

BEFORE = "0015_annotation_attributes"
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration-ocr.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_ocr_migration_{os.getpid()}"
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
            "INSERT INTO project (id, folder, name, org_id, description, setup_type, labeling_guide, visibility, created_at) "
            "VALUES (1, 'p1', 'p1', 1, '', 'Text Recognition (OCR)', '', 'organisation', :now)"
        ),
        {"now": NOW},
    )
    conn.execute(
        sa.text(
            "INSERT INTO project_task (id, project_id, key, type_key, type_version, name, config, position) "
            "VALUES (1, 1, 'text_region', 'text_region', 1, 'Text region', '{\"language\": \"en\"}', 0)"
        )
    )
    conn.execute(
        sa.text("INSERT INTO image (id, project_id, path, width, height) VALUES (1, 1, '/i1.png', 64, 48)")
    )
    conn.execute(
        sa.text(
            "INSERT INTO annotation (id, image_id, task_id, kind, label, x, y, width, height, rotation, created_at) "
            "VALUES (1, 1, 1, 'rect', 'text', 1, 2, 30, 12, 0, :now)"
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
            "INSERT INTO set_annotation (id, set_id, task_id, kind, label, x, y, width, height, rotation, created_at) "
            "VALUES (1, 1, 1, 'rect', 'text', 4, 5, 20, 10, 0, :now)"
        ),
        {"now": NOW},
    )


def _columns(conn: sa.Connection, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(conn).get_columns(table)}


def test_ocr_columns_up_and_down_with_data(engine: sa.Engine) -> None:
    _migrate(engine, BEFORE)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        for table in ("annotation", "set_annotation"):
            assert {"text", "reading_order", "text_meta"} <= _columns(conn, table)
        # Existing rows survive with the new columns empty.
        row = conn.execute(
            sa.text("SELECT label, x, text, reading_order, text_meta FROM annotation WHERE id = 1")
        ).one()
        assert tuple(row) == ("text", 1.0, None, None, None)

    with engine.begin() as conn:
        conn.execute(
            sa.text("UPDATE annotation SET text = :text, reading_order = 2, text_meta = :meta WHERE id = 1"),
            {"text": "60606", "meta": '{"language": "en", "legibility": "legible"}'},
        )
        conn.execute(
            sa.text(
                "UPDATE set_annotation SET text = :text, reading_order = 1, text_meta = :meta WHERE id = 1"
            ),
            {"text": "kept", "meta": '{"language": "fr"}'},
        )
    with engine.connect() as conn:
        found = conn.execute(sa.text("SELECT text, reading_order FROM annotation WHERE id = 1")).one()
        assert tuple(found) == ("60606", 2)
        assert conn.execute(sa.text("SELECT text FROM set_annotation WHERE id = 1")).scalar_one() == "kept"

    _migrate(engine, BEFORE, down=True)
    with engine.connect() as conn:
        for table in ("annotation", "set_annotation"):
            assert not ({"text", "reading_order", "text_meta"} & _columns(conn, table))
        assert conn.execute(sa.text("SELECT label, x FROM annotation WHERE id = 1")).one()._mapping == {
            "label": "text",
            "x": 1.0,
        }
        assert conn.execute(sa.text("SELECT label FROM set_annotation WHERE id = 1")).scalar_one() == "text"

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert conn.execute(sa.text("SELECT text FROM annotation WHERE id = 1")).scalar_one() is None
