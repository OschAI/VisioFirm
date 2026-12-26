"""The webhooks migration, up and down, on a database of its own (SQLite and PostgreSQL)."""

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
_TEXT = next(VERSIONS.glob("*_webhooks.py")).read_text(encoding="utf-8")
DOWN = re.search(r'down_revision = "([^"]+)"', _TEXT).group(1)  # type: ignore[union-attr]
# As text: a statement of raw SQL has no column type to turn a datetime into what SQLite keeps.
NOW = "2026-01-01 00:00:00+00:00"
LONG_SECRET = "gAAAA" + "x" * 200


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[sa.Engine]:
    main = get_engine()
    if main.dialect.name != "postgresql":
        own = create(f"sqlite:///{tmp_path / 'migration-webhooks.db'}")
        yield own
        own.dispose()
        return
    name = f"vf_migration_webhooks_{os.getpid()}"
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
            "visibility, created_at) VALUES (1, 'whproj', 'WH', 1, '', 'Bounding Box', '', 'organisation', :now)"
        ),
        {"now": NOW},
    )
    # A webhook row written before this migration (plain plugin-era columns).
    conn.execute(
        sa.text(
            "INSERT INTO webhook (id, org_id, url, events, secret, enabled, created_at, last_status) "
            "VALUES (1, 1, 'https://legacy.example/hook', '[\"*\"]', 'plain-old-secret', true, :now, '200')"
        ),
        {"now": NOW},
    )


def _rows(conn: sa.Connection, sql: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sa.text(sql))]


def test_webhooks_migration_up_down_with_data(engine: sa.Engine) -> None:
    _migrate(engine, DOWN)
    with engine.begin() as conn:
        _seed(conn)

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        tables = set(sa.inspect(conn).get_table_names())
        assert "webhook_delivery" in tables
        columns = {c["name"] for c in sa.inspect(conn).get_columns("webhook")}
        assert {"project_id", "name", "last_delivery_at"} <= columns
        # Existing rows survive with the new columns defaulted.
        legacy = _rows(conn, "SELECT id, project_id, name, secret FROM webhook WHERE id = 1")
        assert legacy == [(1, None, "", "plain-old-secret")]

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO webhook (id, org_id, project_id, name, url, events, secret, enabled, "
                "created_at, last_status, last_delivery_at) VALUES "
                "(2, 1, 1, 'Project hook', 'https://receiver.example/cb', '[\"annotations.saved\"]', "
                ":secret, true, :now, '200 OK', :now)"
            ),
            {"secret": LONG_SECRET, "now": NOW},
        )
        conn.execute(
            sa.text(
                "INSERT INTO webhook_delivery (webhook_id, event, event_id, payload, status, attempts, "
                "response_status, response_excerpt, duration_ms, created_at, completed_at) VALUES "
                "(2, 'annotations.saved', 'evt1', '{\"event\": \"annotations.saved\"}', 'success', 1, 200, "
                "'ok', 12, :now, :now), (2, 'annotations.saved', 'evt2', '{}', 'failed', 3, 500, 'bad', 30, "
                ":now, :now)"
            ),
            {"now": NOW},
        )

    _migrate(engine, DOWN, down=True)
    with engine.connect() as conn:
        assert "webhook_delivery" not in set(sa.inspect(conn).get_table_names())
        columns = {c["name"] for c in sa.inspect(conn).get_columns("webhook")}
        assert not ({"project_id", "name", "last_delivery_at"} & columns)
        rows = _rows(conn, "SELECT id, org_id, url, secret FROM webhook ORDER BY id")
        assert rows[0] == (1, 1, "https://legacy.example/hook", "plain-old-secret")
        assert rows[1][0] == 2 and len(rows[1][3]) == 128
        # Unrelated data is untouched.
        assert _rows(conn, "SELECT folder FROM project") == [("whproj",)]
        assert _rows(conn, "SELECT name FROM organisation") == [("o",)]

    _migrate(engine, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []
        assert _rows(conn, "SELECT COUNT(*) FROM webhook_delivery") == [(0,)]
        assert _rows(conn, "SELECT COUNT(*) FROM webhook") == [(2,)]
