"""Deleting a project for good: its record, then its folder. Every deletion of a project goes through here.

The name is the project's own, letter by letter: one that had to be cleaned or cut out of a path may mean
something else. And the folder is the project's own: directly in the projects folder, and not another one of
that name. Whatever else is asked for is refused before anything is changed.
"""

from __future__ import annotations

import gc
import logging
import os
import shutil
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from unicodedata import normalize

from visiofirm.config import get_settings
from visiofirm.core.filenames import folder_key
from visiofirm.db import media
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.removal_lock import held_for_removal
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import Conflict, NotFound, StorageUnavailable, ValidationFailed
from visiofirm.plugins import registry
from visiofirm.services.project_names import namesakes
from visiofirm.storage import require_open, take_out

logger = logging.getLogger(__name__)

ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None]

STILL_THERE = (
    "The project is still there, archived, perhaps without some of its files: delete it again to end this"
)
# Windows keeps a file that somebody still has open: tried again, a quarter of a second later.
ATTEMPTS = 20 if os.name == "nt" else 1


@dataclass(frozen=True, slots=True)
class Removal:
    """A project that may be deleted, and where its files are."""

    repo: ProjectRepository
    place: Path  # with the projects folder resolved, but not itself: it may be a link
    record_only: bool = False  # the folder is another project's, on a disk that takes the two names for one

    def carry_out(self) -> None:
        """Delete its files in the object storage, the record, then the folder; of a link only the link.

        StorageUnavailable when one of those files stays: the project does too then, archived, and can be deleted
        again. FolderLeft when only the folder stays.
        """
        require_open()
        if registry.storage is None:
            self.repo.delete()
        else:
            with held_for_removal(self.repo.project_id) as free:
                if not free:
                    raise Conflict("This project is being deleted", project=self.repo.folder)
                self.repo.project.archive()  # nobody adds a file from here on: see ``placing._send``
                self._take_out()
                with self.repo.project_scope.changing_objects():
                    if not self.repo.project.is_archived():
                        raise Conflict(
                            "The project was unarchived while it was being deleted, and has lost files in the "
                            "object storage: delete it again to end this",
                            project=self.repo.folder,
                        )
                    self.repo.delete()
        if self.record_only:
            return
        reason = "something in it is still there"
        for _ in range(ATTEMPTS):
            reason = _remove(self.place) or reason
            if not os.path.lexists(self.place):
                return
            gc.collect()
            time.sleep(0.25)
        raise FolderLeft(
            f"The project is deleted, but its folder is not ({reason}): remove it by hand",
            folder=str(self.place),
        )

    def _take_out(self) -> None:
        """Delete what its records name from the storage."""
        files = media.files_of(self.repo.project_scope)
        try:
            stayed = take_out(self.place, files)
        except StorageUnavailable as exc:
            raise StorageUnavailable(f"{exc.detail}. {STILL_THERE}", project=self.repo.folder) from exc
        if stayed:
            logger.error(
                "The object storage kept %s files, the first: %s", len(stayed), next(iter(stayed.items()))
            )
            raise StorageUnavailable(
                f"The media storage did not delete {len(stayed)} of {len(files)} files. {STILL_THERE}",
                project=self.repo.folder,
            )


class FolderLeft(Conflict):
    """The project is gone, and its folder could not be removed."""


def removal_of(name: str, projects_folder: str | Path | None = None) -> Removal:
    """The project of exactly this name, to be deleted; nothing is changed yet.

    ``projects_folder`` is the server's own unless given. NotFound without such a project, ValidationFailed
    for a folder that is no project's, or not this one's.
    """
    root = Path(projects_folder or get_settings().projects_dir).resolve()
    if name in ("", ".", "..") or "/" in name or "\\" in name:
        raise NotFound("Project not found", project=name[:80])
    place = root / name
    record = get_organisation_store().project_record(name)
    if record is None or record.name != name:
        if name in {folder.name for folder in root.glob("*")}:  # Windows finds ``Cars`` for ``Cars `` too
            raise ValidationFailed(
                f"No project is called {name!r}, so its folder is left as it is: {place}. "
                "`visiofirm db status` lists what no project has",
                project=name,
            )
        raise NotFound("Project not found", project=name[:80])
    if place.exists() and not place.is_dir():
        raise ValidationFailed(f"Not deleted: {place} is not a folder", project=name)
    repo = ProjectRepository.open(place)
    if namesake := whose_folder(name, place):
        if repo.project.a_file() is None:
            return Removal(repo, place, record_only=True)
        raise ValidationFailed(
            f"Not deleted: on this disk {name!r} has one folder with {namesake!r}, and both may have files in it. "
            f"Delete the images and videos of {name!r} first",
            project=name,
        )
    _check_place(repo, place, own=root == get_settings().projects_dir.resolve())
    if repo.project.a_file() is None and not repo.made_its_folder() and (stray := _stray_file(place)):
        raise ValidationFailed(
            f"Not deleted: the folder of {name!r} holds files that are not known to be its own, such as "
            f"{stray.relative_to(place)}. Move them away first: {place}",
            project=name,
        )
    return Removal(repo, place)


def whose_folder(name: str, place: Path) -> str | None:
    """Another project, or another name on the disk, that this folder belongs to as well."""
    if place.is_symlink() or not place.exists():
        return None
    for other in namesakes(name):
        there = place.with_name(other)
        if there.exists() and there.samefile(place):
            return other
    written = os.listdir(place.parent)
    if name in written:
        return None
    # An older macOS writes every accent in its own way, whatever it was given.
    same = [one for one in written if folder_key(one) == folder_key(name)]
    if any(normalize("NFC", one) == normalize("NFC", name) for one in same):
        return None
    return next(iter(same), None)


def _stray_file(place: Path) -> Path | None:
    """A file in the folder of a project without images and videos, but for what the server keeps there itself."""
    if place.is_symlink():
        return None
    for path in sorted(place.rglob("*")):
        first = path.relative_to(place).parts[0]
        ours = first == "thumbnails" or first.startswith("config.db")
        if not ours and not path.name.startswith(".") and not path.is_dir():
            return path
    return None


def remove_project(name: str, projects_folder: str | Path | None = None) -> None:
    """Delete the project of exactly this name, with its folder. See :func:`removal_of` for what is refused."""
    removal_of(name, projects_folder).carry_out()


def _check_place(repo: ProjectRepository, place: Path, *, own: bool) -> None:
    """The record has a folder's name only: that this is the one of that name, its pictures tell.

    Without pictures, or with those of a server that was moved, it is in the server's own projects folder.
    """
    path = repo.project.a_file()
    homes = [folder for folder in Path(path).parents if folder.name == repo.folder] if path else []
    if any(home.resolve() == place.resolve() for home in homes):
        return
    elsewhere = next((home for home in homes if home.is_dir()), None)
    if elsewhere is not None or not own:
        where = f": they are in {elsewhere}" if elsewhere is not None else ""
        raise ValidationFailed(
            f"Not deleted: the files of {repo.folder!r} are not in {place.parent}{where}", project=repo.folder
        )


def _remove(place: Path) -> str | None:
    """Remove a folder, or a link to one; why something of it stayed."""
    kept: list[str] = []

    def left(remove: Callable[[str], object], path: str, error: ExcInfo) -> None:
        # Windows removes no file that is read-only. What a link leads to keeps its rights.
        if os.name == "nt" and not os.path.islink(path):
            try:
                os.chmod(path, stat.S_IWRITE)
                remove(path)
                return
            except OSError:
                pass  # a lock that lingers, for the next attempt
        kept.append(_said(error[1], Path(path)))

    try:
        if place.is_symlink():
            place.unlink()
        elif place.exists():
            shutil.rmtree(place, onerror=left)
    except OSError as exc:
        kept.append(_said(exc, place))
    return kept[0] if kept else None


def _said(error: BaseException, path: Path) -> str:
    reason = error.strerror if isinstance(error, OSError) else None
    return f"{reason or error}: {path.name}"
