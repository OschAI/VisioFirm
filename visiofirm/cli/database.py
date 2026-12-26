"""This install's database: its state, upgrades, and what an older version left."""

from __future__ import annotations

import argparse
from pathlib import Path

from visiofirm.cli import console, settings_file
from visiofirm.cli.arguments import Commands, group
from visiofirm.config import get_settings
from visiofirm.services.media.strays import strays
from visiofirm.services.project_names import alike


def db_status(args: argparse.Namespace) -> int:
    from visiofirm.db.engine import address
    from visiofirm.db.schema import current_revision, head_revision

    settings = get_settings()
    url = address()
    # Read as it is: an upgrade would shut out the version that people may still be running.
    not_made_yet = url.get_backend_name() == "sqlite" and not Path(url.database or "").is_file()
    current, head = None if not_made_yet else current_revision(), head_revision()
    console.heading("Storage")
    console.table(
        ["Field", "Value"],
        [
            ["Backend", url.get_backend_name()],
            ["Database", settings_file.shown("VISIOFIRM_DATABASE_URL", settings.database_url)],
            ["Schema", current or "(empty)"],
            ["Latest", head],
            ["Up to date", "yes" if current == head else "no — run `visiofirm db upgrade`"],
            ["Cache directory", settings.cache_dir],
            ["Projects", settings.projects_dir],
            ["Model weights", settings.weights_dir],
        ],
    )
    if current == head:
        for names in alike():
            console.warn(
                f"One folder on macOS and Windows: {', '.join(names)}. Do not move this install there as it is."
            )
        if left := list(strays()):
            console.heading("Without a record")
            for path in left:
                console.info(str(path))
            console.hint(
                "No project has these, so nobody sees them. An earlier version left them when it was stopped while it "
                "added files. VisioFirm does not delete them: keep what you need, and remove the rest."
            )
    return 0


def db_upgrade(args: argparse.Namespace) -> int:
    from visiofirm.db.schema import migrate

    console.success(f"Schema at revision {migrate()}.")
    return 0


def db_import(args: argparse.Namespace) -> int:
    """Pull a pre-1.4 install -- one SQLite file per project -- into this one."""
    from visiofirm.migrate import migrate_all

    settings = get_settings()
    settings.ensure_layout()
    # The same steps a server start performs: pre-1.4 project folders sit in
    # the cache root, so the layout move has to happen before the import
    # looks for them.
    report = migrate_all(settings)
    if not report:
        console.info("Nothing to import; this install is already current.")
        return 0
    console.success(f"Imported {report.users} account(s) and {len(report.projects)} project(s).")
    for name in report.projects:
        console.hint(f"  {name}")
    console.hint("The original files were renamed to *.imported, not deleted.")
    return 0


def add_commands(sub: Commands) -> None:
    actions = group(sub, "db", "Storage: schema state and upgrades.")
    actions.add_parser("status", help="Backend, schema revision and paths.").set_defaults(run=db_status)
    actions.add_parser("upgrade", help="Apply any pending migrations.").set_defaults(run=db_upgrade)
    actions.add_parser("import", help="Import a pre-1.4 install into this one.").set_defaults(run=db_import)
