"""One-shot upgrade of the on-disk cache layout.

Pre-1.4 kept project folders directly in the cache root, interleaved with
``weights/``, ``tmp/``, ``users.db`` and ``secret.key``.  That is why listing
projects had to special-case reserved names and why a project called "weights"
was unrepresentable.  Projects now live under ``projects/``.

Run on startup; it is idempotent and only moves directories that actually look
like a project (they contain ``config.db``).
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from visiofirm.config import Settings, get_settings
from visiofirm.db.legacy import ImportReport

logger = logging.getLogger(__name__)

RESERVED = {"projects", "weights", "tmp", "uploads", "temp_chunks", "logs"}


def _looks_like_project(path: Path) -> bool:
    return path.is_dir() and (path / "config.db").is_file()


def migrate_layout(settings: Settings | None = None) -> list[str]:
    """Move pre-1.4 project folders under ``projects/``. Returns what moved."""
    settings = settings or get_settings()
    settings.ensure_layout()

    moved: list[str] = []
    for entry in sorted(settings.cache_dir.iterdir()):
        if entry.name in RESERVED or entry.name.startswith(".") or not _looks_like_project(entry):
            continue
        destination = settings.projects_dir / entry.name
        if destination.exists():
            logger.warning("Not moving %s: %s already exists", entry.name, destination)
            continue
        shutil.move(str(entry), str(destination))
        moved.append(entry.name)
        logger.info("Moved project %s into %s", entry.name, settings.projects_dir)
    return moved


def migrate_all(settings: Settings | None = None) -> ImportReport:
    """Move the layout, bring the schema up to date, then import old files.

    Three steps that each do nothing on an install already in the current
    shape, so this is safe to run on every startup.
    """
    settings = settings or get_settings()
    moved = migrate_layout(settings)
    if moved:
        logger.info("Layout migration moved %d project(s): %s", len(moved), ", ".join(moved))

    from visiofirm.db.legacy import import_legacy_install
    from visiofirm.db.schema import migrate

    migrate()
    report = import_legacy_install(settings.projects_dir, settings.users_db)
    if report:
        logger.info(
            "Imported %d account(s) and %d project(s) from the pre-1.4 layout: %s",
            report.users,
            len(report.projects),
            ", ".join(report.projects) or "none",
        )
    return report
