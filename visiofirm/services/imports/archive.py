"""Unpacking the archives of an upload."""

from __future__ import annotations

import errno
import lzma
import os
import posixpath
import shutil
import tarfile
import zipfile
import zlib
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path, PurePosixPath
from typing import IO

from visiofirm.errors import ValidationFailed

# Endings of what :func:`unpack_into` reads.
UNPACKED = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")
_NO_SUCH_NAME = {errno.EEXIST, errno.EISDIR, errno.ENOTDIR, errno.ENAMETOOLONG}
if os.name == "nt":  # a folder that has the name, a character that no name may have, a path that is too long
    _NO_SUCH_NAME |= {errno.EACCES, errno.EINVAL, errno.ENOENT}
_LINKS = 10  # a link to a link to a link

# Of an archive that is broken, encrypted (a RuntimeError) or packed in a way that Python has not.
BROKEN = (
    ValidationFailed,
    OSError,
    EOFError,
    RuntimeError,
    lzma.LZMAError,
    tarfile.TarError,
    zipfile.BadZipFile,
    zlib.error,
)


def fault_in(error: Exception) -> str:
    """Why an archive was not read, one of :data:`BROKEN`, in words for people."""
    return error.detail if isinstance(error, ValidationFailed) else "not a readable archive"


Member = tuple[str, int, Callable[[], IO[bytes] | None]]


def _safe_member(name: str) -> PurePosixPath | None:
    """An archive member's path, or ``None`` when it would land outside the folder on any system.

    Old Windows programs write a backslash between folders.
    """
    path = PurePosixPath(name.replace("\\", "/"))
    if not path.parts or path.is_absolute() or ".." in path.parts or ":" in path.parts[0]:
        return None
    return path


def _zipped(bundle: zipfile.ZipFile) -> Iterator[Member]:
    for member in bundle.infolist():
        if not member.is_dir() and not member.orig_filename.endswith("\\"):
            yield member.orig_filename, member.file_size, partial(bundle.open, member)


def _tarred(bundle: tarfile.TarFile) -> Iterator[Member]:
    members = bundle.getmembers()
    by_name = {posixpath.normpath(member.name): member for member in members}
    for member in members:
        if not member.isdir():
            file = _file_of(by_name, member)
            size = 0 if file is None else file.size
            yield member.name, size, _nothing if file is None else partial(bundle.extractfile, file)


def _file_of(by_name: dict[str, tarfile.TarInfo], member: tarfile.TarInfo) -> tarfile.TarInfo | None:
    """The member itself, or the one that a link leads to; ``None`` for a link to anything else, or a device."""
    for _ in range(_LINKS):
        if member.isfile():
            return member
        if not (member.issym() or member.islnk()):
            return None
        beside = posixpath.dirname(member.name) if member.issym() else ""
        found = by_name.get(posixpath.normpath(posixpath.join(beside, member.linkname)))
        if found is None:
            return None
        member = found
    return None


def _nothing() -> None:
    """What a link that leads out holds for us."""


def unpack_archive(archive: Path) -> list[str]:
    """Extract an archive next to itself, into a folder named after it, then delete it."""
    refused = unpack_into(archive, archive.with_suffix(""))
    archive.unlink()
    return refused


Wanted = Callable[[PurePosixPath, int], bool]


def unpack_into(
    archive: Path, target: Path, *, from_root: bool = False, wanted: Wanted | None = None
) -> list[str]:
    """Extract a ``.zip``, or a ``.tar`` compressed or not, into a folder.

    Members that would escape the folder, links that lead out of the archive, and devices are skipped and their
    names given; a link to another member is a copy of it. The declared size is checked against the free
    disk before a byte is written. With ``from_root`` a name from the root of a disk is placed below the folder,
    and is no escape. ``wanted`` is asked for each file, by its path and size, whether to extract it.
    """
    if archive.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive) as zipped:
            return _extract(_chosen(_zipped(zipped), wanted), target, archive, from_root)
    with tarfile.open(archive) as tarred:
        return _extract(_chosen(_tarred(tarred), wanted), target, archive, from_root)


def _chosen(members: Iterator[Member], wanted: Wanted | None) -> list[Member]:
    if wanted is None:
        return list(members)
    return [held for held in members if (path := _safe_member(held[0])) and wanted(path, held[1])]


def _extract(members: list[Member], target: Path, archive: Path, from_root: bool) -> list[str]:
    target.mkdir(parents=True, exist_ok=True)
    if sum(size for _, size, _ in members) > shutil.disk_usage(target).free:
        raise ValidationFailed("Not enough disk space to extract the archive", archive=archive.name)
    refused: list[str] = []
    for name, _, open_member in members:
        relative = _safe_member(name.lstrip("/\\") if from_root else name)
        source = None if relative is None else open_member()
        if relative is None or source is None:
            refused.append(name)
            continue
        destination = target.joinpath(*relative.parts)
        try:
            if os.name == "nt" and ":" in str(relative):  # it would be a hidden part of another file
                raise OSError(errno.EINVAL, "No name of a file")
            destination.parent.mkdir(parents=True, exist_ok=True)
            sink = destination.open("wb")
        except OSError as exc:
            if exc.errno not in _NO_SUCH_NAME:
                raise
            raise ValidationFailed(
                f"{name[:80]!r} cannot be written: this system takes no such name, or a file and a folder have one name",
                archive=archive.name,
            ) from exc
        with source, sink:
            shutil.copyfileobj(source, sink)
    return refused
