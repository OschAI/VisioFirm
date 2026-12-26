"""Files in the projects' folders that no record names, as versions before 2.0 left them when they were stopped."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from visiofirm.config import get_settings
from visiofirm.db.repository import ProjectRepository
from visiofirm.services.media import journal
from visiofirm.services.media.placing import recorded


def strays() -> Iterator[Path]:
    """Folders without a project, and images and videos without a record. What is being placed is none of them."""
    known = {folder for folder, _info in ProjectRepository.catalogue()}
    in_work = journal.in_work([])
    for root in sorted(get_settings().projects_dir.iterdir()):
        if not root.is_dir() or root.name.startswith("."):
            continue
        if root.name not in known:
            yield root
            continue
        repo = ProjectRepository.open(root)
        there = [
            path
            for folder in (repo.images_dir, repo.videos_dir)
            for path in folder.rglob("*")
            if path.is_file() and not path.name.startswith(".") and str(path.resolve()) not in in_work
        ]
        yield from sorted(set(there) - recorded(repo, there))
