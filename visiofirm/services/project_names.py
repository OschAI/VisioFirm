"""The names of projects' folders: two that some disk has as one are one name.

macOS and Windows tell neither ``Cars`` from ``cars`` nor two spellings of one accent apart, and a server can be
moved there.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import groupby
from pathlib import Path

from visiofirm.core.filenames import folder_key
from visiofirm.db.organisations import get_organisation_store


def is_taken(projects_folder: str | Path) -> Callable[[str], bool]:
    """Whether a folder has this name, or a project does, wherever its folder is; the projects are read once."""
    known = {folder_key(folder) for folder in get_organisation_store().project_folders()}
    return lambda name: (Path(projects_folder) / name).exists() or folder_key(name) in known


def namesakes(name: str) -> list[str]:
    """The other projects whose folder is the same as this one's on some disks."""
    folders = get_organisation_store().project_folders()
    return [folder for folder in folders if folder != name and folder_key(folder) == folder_key(name)]


def alike() -> list[tuple[str, ...]]:
    """The projects, made by older versions, that are one folder on some disks."""
    folders = sorted(get_organisation_store().project_folders(), key=lambda one: (folder_key(one), one))
    groups = (tuple(found) for _key, found in groupby(folders, key=folder_key))
    return [group for group in groups if len(group) > 1]
