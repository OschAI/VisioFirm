"""The files an export reads and writes: what is missing is named, and nothing large stays in memory.

How many images it holds is in the archive's comment. The list of what an export lacks is in its archive, as :data:`~visiofirm.schemas.exports.MISSING_LIST`. The API, the page, the
assistant, the SDK and the command line all say what :func:`missing_in` reads there.
"""

from __future__ import annotations

import json
import logging
import uuid
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from io import BytesIO
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from typing import IO

from visiofirm.core.scratch import room_for
from visiofirm.schemas.exports import (
    CONTENTS_HEADER,
    MISSING_HEADER,
    MISSING_LIST,
    ExportContents,
    MissingFiles,
)
from visiofirm.services.exports.picture_names import LIST
from visiofirm.storage import BorrowedFiles, local_path

logger = logging.getLogger(__name__)

NAMED = 20  # files named outside the archive, where the list has them all


class ExportFiles:
    """The files of one export while it is built."""

    def __init__(self, folder: Path, borrowed: BorrowedFiles) -> None:
        self._folder = folder
        self._borrowed = borrowed
        self._made: list[tuple[IO[bytes], Path]] = []
        self.missing: dict[str, None] = {}  # in the order they were asked for
        self.names: dict[str, str] = {}  # of the pictures in it that share a name but for the suffix

    def path(self, path: str) -> str:
        return self._borrowed.path(path)

    def new_archive(self) -> IO[bytes]:
        path = self._folder / f"{uuid.uuid4().hex}.zip"
        self._made.append((path.open("w+b"), path))
        return self._made[-1][0]

    def discard(self, archive: IO[bytes]) -> None:
        """Take a part back off the disk, once it is in the whole."""
        archive.close()
        for made, path in self._made:
            if made is archive:
                path.unlink(missing_ok=True)

    def close(self) -> None:
        for made, _ in self._made:
            made.close()

    def save(self, archive: IO[bytes], target: Path, contents: ExportContents | None = None) -> None:
        """Put a finished archive at ``target``, with the list of what is missing, and what it holds."""
        ours = next((path for made, path in self._made if made is archive), None)
        if ours is not None:
            archive.close()
            ours.replace(target)
        else:  # a plugin's own, usually in memory
            archive.seek(0)
            with target.open("wb") as sink:
                copyfileobj(archive, sink)
        if self.names:
            lines = (
                _line(name)[:-1] + b"\t" + _line(picture) for name, picture in sorted(self.names.items())
            )
            with zipfile.ZipFile(target, "a", zipfile.ZIP_DEFLATED) as combined:
                combined.writestr(LIST, b"".join(lines))
        if self.missing:
            logger.warning("%s lacks %d file(s) that are gone", target.name, len(self.missing))
            with zipfile.ZipFile(target, "a", zipfile.ZIP_DEFLATED) as combined:
                combined.writestr(MISSING_LIST, b"".join(map(_line, self.missing)))
        if contents is not None:
            with zipfile.ZipFile(target, "a") as combined:
                combined.comment = contents.model_dump_json().encode()


_running: ContextVar[ExportFiles | None] = ContextVar("visiofirm_export_files", default=None)


@contextmanager
def exporting(directory: Path) -> Iterator[ExportFiles]:
    """An export that writes into ``directory``; the writers' files go through it until it ends."""
    directory.mkdir(parents=True, exist_ok=True)
    with (
        room_for("this export"),
        TemporaryDirectory(prefix=".export-", dir=directory) as folder,
        BorrowedFiles() as borrowed,
    ):
        files = ExportFiles(Path(folder), borrowed)
        token = _running.set(files)
        try:
            yield files
        finally:
            _running.reset(token)
            files.close()


def new_archive() -> IO[bytes]:
    """An empty file for a writer's archive: on disk during an export, in memory otherwise."""
    files = _running.get()
    return files.new_archive() if files is not None else BytesIO()


def packed(fill: Callable[[zipfile.ZipFile], None]) -> IO[bytes]:
    """A finished archive, with what ``fill`` puts into it."""
    file = new_archive()
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as archive:
        fill(archive)
    file.seek(0)
    return file


def discard(archive: IO[bytes]) -> None:
    """Close a part that is in the whole now, and free its place on the disk."""
    files = _running.get()
    if files is not None:
        files.discard(archive)


def note_missing(name: str) -> None:
    """Name something the archive should hold and does not."""
    files = _running.get()
    if files is None:
        logger.warning("The export lacks %s", name)
    else:
        files.missing[name] = None


def note_name(name: str, picture: str) -> None:
    """Say which picture of the project the archive calls ``name``."""
    if (files := _running.get()) is not None:
        files.names[name] = picture


def file_if_there(path: str) -> str | None:
    """A file of the project on this disk, fetched if need be; None when it is gone."""
    files = _running.get()
    for _ in range(2):  # again if another process moved it while it was looked for
        try:
            found = files.path(path) if files is not None else local_path(path)
            if Path(found).is_file():
                return found
        except FileNotFoundError:
            pass
    return None


def export_file(path: str) -> str | None:
    """The same for a file that belongs in the archive: noted when it is gone."""
    if (found := file_if_there(path)) is None:
        note_missing(Path(path).name)
    return found


def _line(name: str) -> bytes:
    """A name on a line of its own: a line break, a quote and a backslash in it escaped as in JSON."""
    return f"{json.dumps(name, ensure_ascii=False)[1:-1]}\n".encode(errors="backslashreplace")


def missing_in(archive: Path) -> MissingFiles:
    """What an archive that VisioFirm built says it lacks."""
    with zipfile.ZipFile(archive) as held:
        listed = held.read(MISSING_LIST).decode() if MISSING_LIST in held.namelist() else ""
    names = [json.loads(f'"{line}"') for line in listed.split("\n")[:-1]]
    return MissingFiles(count=len(names), names=names[:NAMED])


def contents_in(archive: Path) -> ExportContents | None:
    """How many images an archive that VisioFirm built holds; None for one of videos."""
    with zipfile.ZipFile(archive) as held:
        return ExportContents.said_in(held.comment)


def headers_of(archive: Path) -> dict[str, str]:
    """What the answer that is this archive says of it."""
    contents = contents_in(archive)
    said = {CONTENTS_HEADER: contents.model_dump_json()} if contents else {}
    return said | missing_header(archive)


def missing_header(archive: Path) -> dict[str, str]:
    """The header that says so; none when the archive is whole. Names are escaped, and few enough to fit."""
    missing = missing_in(archive)
    while missing.names and len(json.dumps(missing.names)) > 4000:
        missing.names.pop()
    return {MISSING_HEADER: json.dumps(missing.model_dump())} if missing.count else {}
