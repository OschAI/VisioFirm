"""VisioFirm — fast, mostly-automated annotation for computer vision datasets."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any


def _resolve_version() -> str:
    """The installed version, which comes from the git tag it was built at.

    Three sources, in order of how much they can be trusted:

    1. The installed distribution's metadata -- authoritative, because it is
       what was actually installed.
    2. `_version.py`, which setuptools_scm writes at build time. Present in a
       built tree that has not been installed.
    3. A placeholder, for running straight out of a git clone that has never
       been built or installed. Obviously wrong rather than plausibly wrong.

    Nothing here records a version by hand: the tag is the only source, so a
    release cannot disagree with the package it produced.
    """
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("visiofirm")
    except PackageNotFoundError:
        pass
    try:
        from visiofirm._version import version as built  # type: ignore[import-not-found]
    except ImportError:
        return "0.0.0+unknown"
    return built


__version__ = _resolve_version()

# Importing the API surface eagerly would pull torch, ultralytics and CLIP into
# every `import visiofirm`, costing seconds and ~1GB of RSS before any work is
# requested.  PEP 562 lets the heavy names resolve on first touch instead.
_LAZY_EXPORTS = {
    "create_app": "visiofirm.create_app",
    "VFProjects": "visiofirm.projects",
    "generate_unique_project_name": "visiofirm.projects",
    "ensure_unique_project_name": "visiofirm.projects",
    "extract_archive": "visiofirm.projects",
    "process_local_data_path": "visiofirm.projects",
    "login": "visiofirm.auth_client",
    "VFPreAnnotator": "visiofirm.preannotator",
    "VFBlindTrust": "visiofirm.blindtrust",
    "VFExporter": "visiofirm.exporter",
    "VFImageDownloader": "visiofirm.imagedownloader",
    "VFImageRemover": "visiofirm.imageremover",
    "VFImagePlot": "visiofirm.imageplot",
    "Client": "visiofirm.sdk",
    "AsyncClient": "visiofirm.sdk",
    "Project": "visiofirm.sdk",
    "Job": "visiofirm.sdk",
    "Box": "visiofirm.sdk",
    "Polygon": "visiofirm.sdk",
    "Keypoints": "visiofirm.sdk",
    "Polyline": "visiofirm.sdk",
    "Point": "visiofirm.sdk",
    "TextRegion": "visiofirm.sdk",
    "Settings": "visiofirm.config",
    "get_settings": "visiofirm.config",
}

if TYPE_CHECKING:  # pragma: no cover - import-time typing only
    from visiofirm.auth_client import login
    from visiofirm.blindtrust import VFBlindTrust
    from visiofirm.config import Settings, get_settings
    from visiofirm.create_app import create_app
    from visiofirm.exporter import VFExporter
    from visiofirm.imagedownloader import VFImageDownloader
    from visiofirm.imageplot import VFImagePlot
    from visiofirm.imageremover import VFImageRemover
    from visiofirm.preannotator import VFPreAnnotator
    from visiofirm.projects import (
        VFProjects,  # noqa: F401
        ensure_unique_project_name,
        extract_archive,
        generate_unique_project_name,
        process_local_data_path,
    )
    from visiofirm.sdk import (
        AsyncClient,
        Box,
        Client,
        Job,
        Keypoints,
        Point,
        Polygon,
        Polyline,
        Project,
        TextRegion,
    )

__all__ = ["__version__", *sorted(_LAZY_EXPORTS)]


def __getattr__(name: str) -> Any:
    module_path = _LAZY_EXPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    value = getattr(import_module(module_path), name)
    # Importing `visiofirm.create_app` binds the *submodule* to this package as
    # a side effect, shadowing the function of the same name -- so the first
    # access returned the function and every later one returned the module.
    # Caching the resolved object here both fixes that and skips __getattr__
    # on subsequent lookups.
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return list(__all__)
