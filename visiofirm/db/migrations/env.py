"""Alembic environment, driven programmatically by ``visiofirm.db.schema``.

There is no alembic.ini: the engine and the script location come from
VisioFirm's own settings, so an installed package migrates itself on startup
without the operator running a command.
"""

from __future__ import annotations

from alembic import context
from sqlalchemy import Column, MetaData, String, Table
from sqlalchemy.engine import Connection

from visiofirm.db.engine import get_engine
from visiofirm.db.tables import metadata

target_metadata = metadata


def run_migrations_offline() -> None:
    context.configure(
        url=context.config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


# Alembic makes version_num VARCHAR(32), and revision ids are longer
# (0007_preferences_and_project_lifecycle). SQLite ignores the length;
# PostgreSQL refuses the row. So the table is created wider, and an existing
# one is widened, before Alembic writes to it.
VERSION_NUM_LENGTH = 64


def _wide_version_table(connection: Connection) -> None:
    version = Table(
        "alembic_version",
        MetaData(),
        Column("version_num", String(VERSION_NUM_LENGTH), primary_key=True),
    )
    version.create(connection, checkfirst=True)
    if connection.dialect.name == "postgresql":
        connection.exec_driver_sql(
            f"ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR({VERSION_NUM_LENGTH})"
        )
    connection.commit()


def run_migrations_online() -> None:
    connectable = context.config.attributes.get("connection", None) or get_engine()
    with connectable.connect() as connection:
        _wide_version_table(connection)
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # SQLite cannot ALTER most things; batch mode rebuilds the table
            # instead, so one migration script serves both dialects.
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
