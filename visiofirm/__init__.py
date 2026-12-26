"""VisioFirm — fast, mostly-automated annotation for computer vision datasets."""

from __future__ import annotations

from typing import TYPE_CHECKING

from visiofirm.version import __version__

if TYPE_CHECKING:  # what __getattr__ resolves, for type checkers
    from visiofirm.accounts.auth_client import login
    from visiofirm.blindtrust import VFBlindTrust
    from visiofirm.config import Settings, get_settings
    from visiofirm.create_app import create_app
    from visiofirm.exporter import VFExporter
    from visiofirm.imagedownloader import VFImageDownloader
    from visiofirm.imageplot import VFImagePlot
    from visiofirm.preannotator import VFPreAnnotator
    from visiofirm.projects import (
        VFProjects,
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
    from visiofirm.services.media.remover import VFImageRemover

__all__ = [
    "__version__",
    "AsyncClient",
    "Box",
    "Client",
    "Job",
    "Keypoints",
    "Point",
    "Polygon",
    "Polyline",
    "Project",
    "Settings",
    "TextRegion",
    "VFBlindTrust",
    "VFExporter",
    "VFImageDownloader",
    "VFImagePlot",
    "VFImageRemover",
    "VFPreAnnotator",
    "VFProjects",
    "create_app",
    "ensure_unique_project_name",
    "extract_archive",
    "generate_unique_project_name",
    "get_settings",
    "login",
    "process_local_data_path",
]


def __getattr__(name: str) -> object:
    """Resolve a public name on first use (PEP 562).

    Importing them all here would pull torch and CLIP into every ``import
    visiofirm``, costing seconds and about 1 GB of memory before any work is
    requested.
    """
    value = _load(name)
    # Importing `visiofirm.create_app` binds the *submodule* to this package as
    # a side effect, shadowing the function of the same name -- so the first
    # access returned the function and every later one returned the module.
    # Caching the resolved object here both fixes that and skips __getattr__
    # on subsequent lookups.
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return list(__all__)


def _load(name: str) -> object:
    match name:
        case "Settings":
            from visiofirm.config import Settings

            return Settings
        case "VFBlindTrust":
            from visiofirm.blindtrust import VFBlindTrust

            return VFBlindTrust
        case "VFExporter":
            from visiofirm.exporter import VFExporter

            return VFExporter
        case "VFImageDownloader":
            from visiofirm.imagedownloader import VFImageDownloader

            return VFImageDownloader
        case "VFImagePlot":
            from visiofirm.imageplot import VFImagePlot

            return VFImagePlot
        case "VFImageRemover":
            from visiofirm.services.media.remover import VFImageRemover

            return VFImageRemover
        case "VFPreAnnotator":
            from visiofirm.preannotator import VFPreAnnotator

            return VFPreAnnotator
        case "create_app":
            from visiofirm.create_app import create_app

            return create_app
        case "get_settings":
            from visiofirm.config import get_settings

            return get_settings
        case "login":
            from visiofirm.accounts.auth_client import login

            return login
    return _load_from_sdk(name)


def _load_from_sdk(name: str) -> object:
    match name:
        case "AsyncClient":
            from visiofirm.sdk import AsyncClient

            return AsyncClient
        case "Box":
            from visiofirm.sdk import Box

            return Box
        case "Client":
            from visiofirm.sdk import Client

            return Client
        case "Job":
            from visiofirm.sdk import Job

            return Job
        case "Keypoints":
            from visiofirm.sdk import Keypoints

            return Keypoints
        case "Point":
            from visiofirm.sdk import Point

            return Point
        case "Polygon":
            from visiofirm.sdk import Polygon

            return Polygon
        case "Polyline":
            from visiofirm.sdk import Polyline

            return Polyline
        case "Project":
            from visiofirm.sdk import Project

            return Project
        case "TextRegion":
            from visiofirm.sdk import TextRegion

            return TextRegion
    return _load_from_projects(name)


def _load_from_projects(name: str) -> object:
    match name:
        case "VFProjects":
            from visiofirm.projects import VFProjects

            return VFProjects
        case "ensure_unique_project_name":
            from visiofirm.projects import ensure_unique_project_name

            return ensure_unique_project_name
        case "extract_archive":
            from visiofirm.projects import extract_archive

            return extract_archive
        case "generate_unique_project_name":
            from visiofirm.projects import generate_unique_project_name

            return generate_unique_project_name
        case "process_local_data_path":
            from visiofirm.projects import process_local_data_path

            return process_local_data_path
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
