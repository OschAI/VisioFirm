"""What 3D scenes need installed, and which projects have them."""

from __future__ import annotations

import importlib.util

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import ImageRecord
from visiofirm.errors import ValidationFailed

# What the ``scenes`` extra installs, by the module each reader imports.
REQUIRED_MODULES = ("trimesh", "laspy", "pypcd4", "scipy")
INSTALL_HINT = "pip install 'visiofirm[scenes]'"


def missing_modules() -> list[str]:
    """What the ``scenes`` extra would add, of what is not installed."""
    return [name for name in REQUIRED_MODULES if importlib.util.find_spec(name) is None]


def require_support(missing: list[str] | None = None) -> None:
    """Refuse where modules are ``missing``: this process's, unless told those of another."""
    missing = missing_modules() if missing is None else missing
    if missing:
        raise ValidationFailed("3D scenes need the 'scenes' extra", missing=missing, hint=INSTALL_HINT)


def require_scene(repo: ProjectRepository, filename: str) -> ImageRecord:
    """One of a 3D Scene project's scenes."""
    if not repo.setup_type.is_scene:
        raise ValidationFailed("Only a 3D Scene project has scenes", project=repo.folder)
    return repo.images.named(filename)


def require_photographs(repo: ProjectRepository) -> None:
    """Refuse a 3D Scene project where an image model is asked to look: its files are not pictures."""
    if repo.setup_type.is_scene:
        raise ValidationFailed(
            "Image models do not run on 3D scenes: use view_scene, scene_box and fit_scene_box",
            project=repo.folder,
        )
