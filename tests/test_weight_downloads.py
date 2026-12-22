"""A model that cannot be downloaded is said to be so."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from visiofirm.errors import InferenceFailed
from visiofirm.utils import downloader

NAME = "yolo26n.pt"


@pytest.fixture
def cache(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(downloader, "WEIGHTS_FOLDER", str(tmp_path))
    monkeypatch.setattr(downloader, "known_models", lambda: {NAME})
    return tmp_path


def _ultralytics(monkeypatch, download: Callable[[Path], str]) -> None:
    """Stand in for the part of ultralytics a download uses, without the network."""
    downloads = ModuleType("downloads")
    downloads.__dict__["attempt_download_asset"] = download
    for name in ("ultralytics", "ultralytics.utils"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setitem(sys.modules, "ultralytics.utils.downloads", downloads)


def _whole(path: Path) -> str:
    path.write_bytes(b"weight")
    return str(path)


def _dropped(path: Path) -> str:
    raise ConnectionError("Download failure")


def _missing(path: Path) -> str:
    """What ultralytics does for an asset the release does not list."""
    return str(path)


def _disk_full(path: Path) -> str:
    raise MemoryError("Insufficient free disk space")


def _unwritable(path: Path) -> str:
    raise PermissionError(13, "Permission denied", str(path))


@pytest.mark.parametrize("failing", [_dropped, _missing, _disk_full, _unwritable])
def test_a_failed_download_is_reported_and_tried_again(cache, monkeypatch, failing) -> None:
    _ultralytics(monkeypatch, failing)
    with pytest.raises(InferenceFailed, match="Could not download"):
        downloader.get_or_download_model(NAME)

    _ultralytics(monkeypatch, _whole)
    assert downloader.get_or_download_model(NAME) == str((cache / NAME).resolve())
