"""Answers why an install is not working, without the web page."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from visiofirm.accounts.user import init_db
from visiofirm.cli import console
from visiofirm.cli.arguments import Commands
from visiofirm.config import get_settings
from visiofirm.db.users import get_account_store


def doctor(args: argparse.Namespace) -> int:
    """Answer 'why is it not working?' without needing the web UI."""
    import importlib.util

    from visiofirm.version import __version__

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
    _tell_of_trackers()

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


def _tell_of_trackers() -> None:
    """Which OpenCV trackers are gone and what brings them back; nothing where all are there."""
    from visiofirm.inference.opencv_build import REPLACED, repair_here
    from visiofirm.inference.tracking.opencv import missing_trackers

    if missing := missing_trackers():
        console.info(f"\n{REPLACED}: the video trackers {', '.join(missing)} are missing.")
        console.info(f"Bring them back with: {repair_here()}")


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
    from visiofirm.db.engine import address

    url = address()
    try:
        from visiofirm.db.schema import current_revision

        revision = current_revision()
    except Exception as exc:  # the point is to report, not raise
        return f"{url.get_backend_name()} — unreachable: {exc}"
    return f"{url.get_backend_name()} — schema {revision or '(empty, run `visiofirm db upgrade`)'}"


def _account_count() -> str:
    try:
        init_db()
        count = len(get_account_store().users())
    except Exception as exc:
        return f"unreadable: {exc}"
    return str(count) if count else "0 — register at /auth/register or run `visiofirm users add`"


def add_commands(sub: Commands) -> None:
    sub.add_parser("doctor", help="Report what is installed and reachable.").set_defaults(run=doctor)
