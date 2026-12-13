"""Projects, storage and diagnosis."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from visiofirm.cli import console
from visiofirm.config import get_settings
from visiofirm.db.accounts import get_account_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound
from visiofirm.models.user import init_db


def list_projects(args: argparse.Namespace) -> int:
    init_db()
    store = get_account_store()
    console.heading("Projects")
    rows = []
    for folder, info in ProjectRepository.catalogue():
        record = store.project_record(folder)
        owner = store.organisation(record.org_id).slug if record else "—"
        try:
            stats = ProjectRepository.open(get_settings().projects_dir / folder).statistics()
            progress = f"{stats.annotated_images}/{stats.total_images}"
        except NotFound:
            progress = "—"
        rows.append([folder, info.name, str(info.setup_type), owner, progress, info.created_at[:19]])
    console.table(["Folder", "Name", "Type", "Workspace", "Annotated", "Created"], rows)
    return 0


def show_project(args: argparse.Namespace) -> int:
    init_db()
    root = get_settings().projects_dir / args.project
    try:
        repo = ProjectRepository.open(root)
    except NotFound:
        console.error(f"No project named '{args.project}'.")
        return 1
    info, stats = repo.info(), repo.statistics()
    record = get_account_store().project_record(repo.folder)
    console.heading(info.name)
    console.table(
        ["Field", "Value"],
        [
            ["Folder", repo.folder],
            ["Type", str(info.setup_type)],
            ["Description", info.description or "—"],
            ["Created", info.created_at],
            ["Visibility", record.visibility if record else "—"],
            ["Archived", "yes" if record and record.archived else "no"],
            ["Classes", ", ".join(repo.classes()) or "—"],
            ["Images", stats.total_images],
            ["Annotated", stats.annotated_images],
            ["Reviewed", stats.reviewed_images],
            ["Media", str(root)],
        ],
    )
    if stats.class_distribution:
        console.heading("Class distribution")
        console.table(["Class", "Annotations"], sorted(stats.class_distribution.items()))
    return 0


def delete_project(args: argparse.Namespace) -> int:
    init_db()
    root = get_settings().projects_dir / args.project
    try:
        repo = ProjectRepository.open(root)
    except NotFound:
        console.error(f"No project named '{args.project}'.")
        return 1
    if not args.yes and console.interactive():
        stats = repo.statistics()
        console.warn(f"This deletes {stats.total_images} image(s) and every annotation on them.")
        if not console.confirm(f"Delete '{args.project}' permanently", default=False):
            console.info("Left alone.")
            return 0
    repo.delete()
    shutil.rmtree(root, ignore_errors=True)
    console.success(f"Deleted '{args.project}'.")
    return 0


def archive_project(args: argparse.Namespace) -> int:
    """Archive (read-only, hidden from the dashboard) or unarchive a project."""
    init_db()
    store = get_account_store()
    if store.project_record(args.project) is None:
        console.error(f"No project named '{args.project}'.")
        return 1
    archived = args.action == "archive"
    store.set_archived(args.project, archived)
    console.success(f"{'Archived' if archived else 'Unarchived'} '{args.project}'.")
    return 0


def db_status(args: argparse.Namespace) -> int:
    from sqlalchemy.engine import make_url

    from visiofirm.db.schema import current_revision, head_revision

    settings = get_settings()
    url = make_url(settings.database_url)
    init_db()
    current, head = current_revision(), head_revision()
    console.heading("Storage")
    console.table(
        ["Field", "Value"],
        [
            ["Backend", url.get_backend_name()],
            ["Database", url.render_as_string(hide_password=True)],
            ["Schema", current or "(empty)"],
            ["Latest", head],
            ["Up to date", "yes" if current == head else "no — run `visiofirm db upgrade`"],
            ["Cache directory", settings.cache_dir],
            ["Projects", settings.projects_dir],
            ["Model weights", settings.weights_dir],
        ],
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


def doctor(args: argparse.Namespace) -> int:
    """Answer 'why is it not working?' without needing the web UI."""
    import importlib.util
    import sys

    from visiofirm import __version__

    settings = get_settings()
    console.heading(f"VisioFirm {__version__}")
    console.table(
        ["Check", "Result"],
        [
            ["Python", sys.version.split()[0]],
            ["Cache directory", settings.cache_dir],
            ["Writable", "yes" if _writable(settings.cache_dir) else "NO"],
            ["Config file", settings.config_file if settings.config_file.is_file() else "(none)"],
            ["Database", _database_state()],
            ["Accounts", _account_count()],
            ["Job backend", settings.job_backend],
            ["Device preference", settings.device],
        ],
    )

    console.heading("Optional components")
    rows = []
    for module, purpose in (
        ("torch", "model inference"),
        ("ultralytics", "YOLO detection and segmentation"),
        ("scipy", "MoGe-2 monocular depth, for 3D boxes"),
        ("transformers", "open-vocabulary detection"),
        ("cv2", "video decoding and object tracking"),
        ("redis", "the distributed job queue"),
        ("psycopg", "PostgreSQL"),
        ("matplotlib", "plotting helpers"),
    ):
        found = importlib.util.find_spec(module) is not None
        rows.append([module, "installed" if found else "missing", purpose])
    console.table(["Module", "State", "Needed for"], rows)

    if importlib.util.find_spec("torch") is not None:
        from visiofirm.inference.device import DevicePolicy

        policy = DevicePolicy.resolve(settings.device)
        precision = str(policy.autocast_dtype).replace("torch.", "") if policy.autocast_dtype else "float32"
        console.heading("Inference")
        console.table(
            ["Field", "Value"],
            [["Device", policy.device], ["Precision", precision], ["Why", policy.reason]],
        )
    else:
        console.hint("\nInstall the model stack with: pip install 'visiofirm[inference]'")
    return 0


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".visiofirm-write-test"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _database_state() -> str:
    from sqlalchemy.engine import make_url

    url = make_url(get_settings().database_url)
    try:
        from visiofirm.db.schema import current_revision

        revision = current_revision()
    except Exception as exc:  # noqa: BLE001 - the point is to report, not raise
        return f"{url.get_backend_name()} — unreachable: {exc}"
    return f"{url.get_backend_name()} — schema {revision or '(empty, run `visiofirm db upgrade`)'}"


def _account_count() -> str:
    try:
        init_db()
        count = len(get_account_store().users())
    except Exception as exc:  # noqa: BLE001
        return f"unreadable: {exc}"
    return str(count) if count else "0 — register at /auth/register or run `visiofirm users add`"
