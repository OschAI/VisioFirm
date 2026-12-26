"""How much room the install takes on this machine, counted when it is asked for."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from visiofirm.config import get_settings


def _folder_bytes(folder: Path, skip: tuple[Path, ...] = ()) -> int:
    """Bytes under ``folder`` but not under ``skip``, without following links; 0 when it does not exist."""
    total = 0
    for root, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if Path(root, name) not in skip]
        for name in files:
            try:
                total += Path(root, name).lstat().st_size
            except OSError:  # deleted meanwhile
                continue
    return total


def project_sizes() -> dict[str, int]:
    """The bytes of each project folder, by its name."""
    root = get_settings().projects_dir
    if not root.is_dir():
        return {}
    return {entry.name: _folder_bytes(entry) for entry in root.iterdir() if entry.is_dir()}


def weight_sizes() -> dict[str, int]:
    """The bytes of each file or folder of model weights, by its name."""
    folder = get_settings().weights_dir
    if not folder.is_dir():
        return {}
    return {
        entry.name: _folder_bytes(entry) if entry.is_dir() else entry.stat().st_size
        for entry in folder.iterdir()
    }


def weights_bytes() -> int:
    return _folder_bytes(get_settings().weights_dir)


def other_bytes() -> int:
    """Of the cache folder, without the projects and the weights."""
    settings = get_settings()
    return _folder_bytes(settings.cache_dir, skip=(settings.projects_dir, settings.weights_dir))


def free_bytes() -> int:
    return shutil.disk_usage(get_settings().cache_dir).free


def database_bytes() -> int | None:
    """The SQLite file's; None on PostgreSQL."""
    settings = get_settings()
    if settings.database_url_override:
        return None
    return settings.database_file.stat().st_size if settings.database_file.is_file() else 0
