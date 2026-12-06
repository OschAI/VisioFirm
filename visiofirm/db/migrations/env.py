"""Alembic environment, driven programmatically by ``visiofirm.db.schema``.

There is no alembic.ini: the engine and the script location come from
VisioFirm's own settings, so an installed package migrates itself on startup
without the operator running a command.
"""

from __future__ import annotations

from alembic import context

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


def run_migrations_online() -> None:
    connectable = context.config.attributes.get("connection", None) or get_engine()
    with connectable.connect() as connection:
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
