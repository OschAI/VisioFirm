"""Where project media lives.

By default media stays on local disk, and every path in the database is a local
path. A plugin may register an object-storage backend
(``registry.storage``) that keeps the bucket as the source of truth and local
disk as a cache: files written locally are uploaded with :func:`stored`, and
:func:`local_path` fetches a file back, to stay, before anything opens it.
Work over many files goes through :class:`BorrowedFiles`, which keeps no copy.
Each replica of a deployment then needs no shared volume.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from shutil import rmtree
from types import TracebackType
from typing import TYPE_CHECKING, Self

from anyio import CapacityLimiter, to_thread

from visiofirm.core.scratch import WorkingFolder, disk_is_full, room_for
from visiofirm.errors import StorageFull, StorageUnavailable, VisioFirmError
from visiofirm.plugins import StorageBackend, load_plugins, registry

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository

logger = logging.getLogger(__name__)

THUMBNAIL_SIDE = 256
_THESE = "the files of this project"


@contextmanager
def atomic_write(target: Path) -> Iterator[Path]:
    """A file to write ``target`` into, renamed over it once complete, so no reader sees half of it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f".{uuid.uuid4().hex}.part")  # no longer than any name may be
    try:
        yield partial
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def local_path(path: str | Path) -> str:
    """A local file for ``path``, fetched from object storage if needed.

    A file the storage does not have is a ``FileNotFoundError``, as a missing local one is.
    """
    if registry.storage is not None and not Path(path).is_file():
        with room_for(_THESE), atomic_write(Path(path)) as partial, _answering(path):
            registry.storage.fetch_to(str(path), str(partial))
    return str(path)


@contextmanager
def _answering(path: str | Path) -> Iterator[None]:
    """Tell an outage of the storage and a full disk from a file that is not there."""
    try:
        yield
    except (FileNotFoundError, VisioFirmError):
        raise
    except Exception as exc:  # each kind of storage has errors of its own
        if disk_is_full(exc):
            raise StorageFull(f"Not enough disk space for {_THESE}") from exc
        logger.exception("The object storage failed at %s", path)
        raise StorageUnavailable("The media storage does not answer. Try again in a moment") from exc


class BorrowedFiles:
    """Files read one after another, such as every picture of a project for an export.

    One that only the object storage has is fetched, when it is asked for, into a folder of this
    object's own: another process may put the same file into the project's folder, or read it there,
    and removing it would take it from under that process. The copy goes once later ones take up
    ``KEPT_BYTES``, or at the end; the last one always stays until the next.
    """

    KEPT_BYTES = 256 * 1024 * 1024

    def __init__(self) -> None:
        self._folder: WorkingFolder | None = None  # made for the first file that has to be fetched
        self._held: dict[str, tuple[Path, int]] = {}  # copy and size by path, in the order they came
        self._count = 0

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()

    def close(self) -> None:
        self._held.clear()
        if self._folder is not None:
            self._folder.close()
            self._folder = None

    def path(self, path: str | Path) -> str:
        """A local file with the content and the name of ``path``: itself if it is here, or else a copy."""
        wanted = str(path)
        if registry.storage is None or Path(wanted).is_file():
            return wanted
        if wanted not in self._held:
            with room_for(_THESE), _answering(wanted):
                copy = self._place(wanted)
                registry.storage.fetch_to(wanted, str(copy))
                self._held[wanted] = copy, copy.stat().st_size
            self._make_room()
        return str(self._held[wanted][0])

    def _place(self, path: str) -> Path:
        if self._folder is None:
            self._folder = WorkingFolder()
        self._count += 1
        folder = self._folder.path / str(self._count)
        folder.mkdir()
        return folder / Path(path).name

    def _make_room(self) -> None:
        while len(self._held) > 1 and sum(size for _, size in self._held.values()) > self.KEPT_BYTES:
            copy, _ = self._held.pop(next(iter(self._held)))
            rmtree(copy.parent, ignore_errors=True)


# A storage that hangs may hold these threads, never the ones that answer other requests.
_fetching = CapacityLimiter(8)


async def served_file(path: Path) -> bool:
    """Whether there is a file at ``path``, fetched off the event loop if needed; one that is here never waits."""

    def find(look: Callable[[], str | Path]) -> bool:
        try:
            return Path(look()).is_file()
        except OSError:  # nowhere, or a name no file can have
            return False

    if await to_thread.run_sync(find, lambda: path):
        return True
    if registry.storage is None:
        return False
    return await to_thread.run_sync(find, lambda: local_path(path), limiter=_fetching)


async def with_file(path: Path, work: Callable[[Path], None]) -> None:
    """Run ``work`` on the file, off the event loop; one that only the storage has is fetched, and not kept."""

    def run() -> None:
        with BorrowedFiles() as files:
            work(Path(files.path(path)))

    here = registry.storage is None or await to_thread.run_sync(path.is_file)
    await to_thread.run_sync(run, limiter=None if here else _fetching)


def stored(path: str | Path) -> None:
    """Tell the backend a new file was written under the projects folder.

    It takes the place of what the storage has under that name: a file for a record goes through
    :mod:`visiofirm.services.media.placing`, which sees to it that the name is new.
    """
    if registry.storage is not None:
        with _answering(path):
            registry.storage.upload(str(path))


def is_stored(path: str | Path) -> bool:
    """Whether the object storage has this file, which costs fetching it."""
    if registry.storage is None:
        return False
    with WorkingFolder() as folder, room_for(_THESE), _answering(path):
        try:
            registry.storage.fetch_to(str(path), str(folder.path / Path(path).name))
        except FileNotFoundError:
            return False
    return True


def open_storage() -> StorageBackend | None:
    """The object storage, opened if this process has not done so: a command or script runs no start hook."""
    load_plugins()
    if registry.storage is None and registry.open_storage is not None:
        registry.storage = registry.open_storage()
    return registry.storage


def require_open() -> None:
    """StorageUnavailable if the object storage is known not to work here; it is not asked."""
    if (storage := open_storage()) is not None:
        with _answering("the start"):
            storage.delete_many([])


def take_out(folder: Path, paths: Collection[str]) -> Mapping[str, str]:
    """Delete these files from the object storage, if there is one; answers those that stayed, with the reasons.

    Only a file in the project's ``folder``, all links followed, is the project's own: another is named in the log.
    """
    if not paths or (storage := open_storage()) is None:
        return {}
    home = os.path.join(
        folder.parent.resolve(), folder.name, ""
    )  # the folder may be a link to another project's
    own = {path for path in paths if os.path.realpath(path).startswith(home)}
    if other := sorted(set(paths) - own):
        logger.warning("Not in %s, so left in the object storage if it has them: %s", home, ", ".join(other))
    with _answering(f"the deletion of {len(own)} files"):
        return storage.delete_many(sorted(own))


# The longest side of the image grid's pictures, in pixels.
THUMBNAIL_SIDE = 256


def thumbnail_path(repo: ProjectRepository, image_id: int) -> Path:
    return repo.root / "thumbnails" / f"{image_id}.webp"
