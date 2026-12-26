"""Exports built now and downloaded later, by an agent or from a finished bulk job.

Each waits in a folder of its own under ``tmp/exports/<project>``, named by a
random token. Nothing tells when a link will not be used again, so an archive
goes after a day, or once its project has newer ones enough. One asked for in
the last hour stays: it may still be on its way.
"""

from __future__ import annotations

import os
import re
import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from visiofirm.config import get_settings
from visiofirm.core import scratch
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound
from visiofirm.schemas.exports import ExportContents, MissingFiles
from visiofirm.services.exports.archive import contents_in, missing_in

KEEP_SECONDS = 24 * 3600
KEEP_PER_PROJECT = 5
DOWNLOAD_SECONDS = 3600
_TOKEN = re.compile(r"[0-9a-f]{32}")
# Beside a token's folder: ``.building`` is the folder until its archive is whole, and
# ``.asked`` a file whose time is that of the last download.
_BUILDING, _ASKED = ".building", ".asked"


@dataclass(frozen=True, slots=True)
class Kept:
    token: str
    archive: Path
    url: str

    @property
    def missing(self) -> MissingFiles:
        return missing_in(self.archive)

    @property
    def contents(self) -> ExportContents | None:
        """How many images it holds; None for one of videos."""
        return contents_in(self.archive)


def _root() -> Path:
    return get_settings().tmp_dir / "exports"


def _age(path: Path) -> float:
    """Seconds since it last changed; endless if it is not there, or another export has just removed it."""
    try:
        return time.time() - path.stat().st_mtime
    except FileNotFoundError:
        return float("inf")


def _remove(folder: Path) -> None:
    asked = folder.with_name(folder.name + _ASKED)
    if _age(asked) > DOWNLOAD_SECONDS:
        shutil.rmtree(folder, ignore_errors=True)
        asked.unlink(missing_ok=True)


def sweep() -> None:
    """Remove what has expired, in every project, and what a build or a run that was killed left."""
    scratch.sweep()
    for found in _root().glob("*/*"):
        if found.suffix == _BUILDING:
            # What a build writes to may be the archive alone, not its folder.
            if min(map(_age, (found, *found.glob("*")))) > KEEP_SECONDS:
                shutil.rmtree(found, ignore_errors=True)
        elif _TOKEN.fullmatch(found.name) and _age(found) > KEEP_SECONDS:
            _remove(found)


def keep(repo: ProjectRepository, build: Callable[[Path], Path]) -> Kept:
    """Build an archive in a new folder and keep it; a build that fails leaves nothing."""
    sweep()
    token = uuid.uuid4().hex
    folder = _root() / repo.folder / token
    building = folder.with_name(token + _BUILDING)
    try:
        with scratch.room_for("this export"):
            building.mkdir(parents=True)
        name = build(building).name
        os.utime(building)  # its day, and its place among the newest, begin now
        building.rename(folder)
    finally:
        shutil.rmtree(building, ignore_errors=True)
    finished = [found for found in folder.parent.iterdir() if _TOKEN.fullmatch(found.name)]
    for older in sorted(finished, key=_age)[KEEP_PER_PROJECT:]:
        _remove(older)
    url = f"/api/v1/projects/{quote(repo.folder)}/exports/{token}/{quote(name)}"
    return Kept(token, folder / name, url)


def find(repo: ProjectRepository, token: str, filename: str) -> Path:
    """The archive a link names; an unknown or expired one is not found."""
    folder = _root() / repo.folder / token
    archive = folder / Path(filename).name
    if _TOKEN.fullmatch(token):
        asked = folder.with_name(token + _ASKED)
        if archive.is_file() and _age(folder) <= KEEP_SECONDS:
            asked.touch()
            if archive.is_file():
                return archive
            asked.unlink(missing_ok=True)  # removed in between
    raise NotFound("Export not found, or its link expired: export again", filename=filename)
