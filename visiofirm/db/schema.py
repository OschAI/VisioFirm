"""Bringing the database up to date.

One entry point, :func:`migrate`, run from the application's lifespan so an
installed package migrates itself without the operator running a command.
Alembic does the work; this module only points it at the migrations that ship
inside the package and at the configured engine.
"""

from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from visiofirm.db.engine import get_engine

logger = logging.getLogger(__name__)

MIGRATIONS = Path(__file__).parent / "migrations"


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    # env.py reaches for the engine itself; this is only here because Alembic
    # requires the option to exist.
    config.set_main_option("sqlalchemy.url", "driver://unused")
    return config


def current_revision() -> str | None:
    with get_engine().connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def head_revision() -> str:
    head = ScriptDirectory.from_config(_config()).get_current_head()
    if head is None:
        raise RuntimeError(f"No migrations in {MIGRATIONS}: the installation is incomplete")
    return head


def migrate() -> str:
    """Upgrade to the newest revision and return it."""
    head = head_revision()
    if current_revision() == head:
        return head
    command.upgrade(_config(), "head")
    logger.info("Database schema at revision %s", head)
    return head
