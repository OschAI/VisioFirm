"""Alembic environment, driven programmatically by ``visiofirm.db.schema``.

There is no alembic.ini: the engine and the script location come from
VisioFirm's own settings, so an installed package migrates itself on startup
without the operator running a command.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from alembic import context
from sqlalchemy import Column, MetaData, String, Table, event
from sqlalchemy.engine import Connection

from visiofirm.db.engine import BUSY_TIMEOUT_MS, get_engine, is_sqlite
from visiofirm.db.tables import metadata

target_metadata = metadata
logger = logging.getLogger("visiofirm.db.migrations")  # Alembic runs this file under another name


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


# Of servers that start at once, one upgrades and the others wait for it, on PostgreSQL without a limit. Then they
# find nothing left to do.
WAIT_MS = 600_000
UPGRADE_LOCK = 1_448_300_105  # any number that nothing else locks


def _begin(connection: Connection) -> None:
    if is_sqlite(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    elif not connection.exec_driver_sql(f"SELECT pg_try_advisory_xact_lock({UPGRADE_LOCK})").scalar_one():
        logger.info("Another server is upgrading the database: waiting for it")
        connection.exec_driver_sql(f"SELECT pg_advisory_xact_lock({UPGRADE_LOCK})")


@contextmanager
def _one_transaction(connection: Connection) -> Iterator[None]:
    """Everything or nothing: an upgrade that is broken off leaves the database as it was, and can start again.

    SQLite's driver begins a transaction only before a row is written, and a table made before that stays: so it
    is begun here. Foreign keys are off meanwhile, which cannot be done inside a transaction: dropping a table, to
    make it again with other columns, would delete what points at it.
    """
    if is_sqlite(connection):
        connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
        connection.exec_driver_sql(f"PRAGMA busy_timeout = {WAIT_MS}")
        connection.commit()
    event.listen(connection, "begin", _begin)
    try:
        with context.begin_transaction():
            yield
    finally:
        connection.rollback()
        event.remove(connection, "begin", _begin)
        if is_sqlite(connection):
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
            connection.exec_driver_sql(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            connection.commit()


def run_migrations_online() -> None:
    connectable = context.config.attributes.get("connection", None) or get_engine()
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            transactional_ddl=True,  # Alembic would give each revision a transaction of its own on SQLite
            # SQLite cannot ALTER most things; batch mode rebuilds the table
            # instead, so one migration script serves both dialects.
            render_as_batch=True,
        )
        with _one_transaction(connection):
            _wide_version_table(connection)
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
