"""Adding images and videos to a project, whatever they come from.

A name belongs to the first file that a record gives it to. Whether it is free is asked of the
records, as another server or the object storage alone may have the file, and of this disk. The record
comes before the upload to the storage: of two servers that take a name at the same time one gets the
record, and only that one writes, so the picture that people labelled is never replaced. With a storage
that is done one picture after another, so that hardly any is listed before its file is there.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from shutil import copyfile, copyfileobj, rmtree

from visiofirm import events
from visiofirm.core.scratch import room_for
from visiofirm.db import media
from visiofirm.db.removal_lock import held_for_removal
from visiofirm.db.repository import OWNER_FILE, ProjectRepository
from visiofirm.domain import VideoRecord
from visiofirm.errors import (
    NO_FILES,
    NotFound,
    ProjectArchived,
    StorageFull,
    StorageUnavailable,
    VisioFirmError,
)
from visiofirm.plugins import registry
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services.media.journal import Journal, Line
from visiofirm.services.project_removal import whose_folder
from visiofirm.storage import stored, take_out

logger = logging.getLogger(__name__)

TAKEN = "the project already has a file with this name"
IF_LOST = (
    "If the file that the project has under such a name was lost, an administrator can put it back into the "
    "storage. Deleting the image or video from the project frees the name, but deletes its labels too"
)
_NAMED = 100  # how many files an error names, for a client that sends them again


def recorded(repo: ProjectRepository, places: Iterable[Path]) -> set[Path]:
    """Those of these places in the project's folder that its records name, wherever the files are."""
    wanted = {str(place.resolve()): place for place in places}
    return {wanted[path] for path in media.recorded(repo.project_scope, wanted)}


def put_in_place(source: Path, target: Path) -> bool:
    """Move a file to a place that is free; False, and it stays where it is, when there is one."""
    try:
        os.link(source, target)
    except FileExistsError:
        return False
    except OSError:  # another disk, or one without links
        try:
            sink = target.open("xb")
        except FileExistsError:
            return False
        try:
            with sink, source.open("rb") as given:
                copyfileobj(given, sink)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
    source.unlink()
    return True


def already_there(filename: str) -> RejectedFile:
    return RejectedFile(filename=filename, reason=TAKEN, taken=True)


def advice(rejected: Iterable[RejectedFile]) -> str | None:
    """What an answer adds, once, when names were taken. Whether a file is lost is not looked up: that
    would fetch it, and keep others waiting while the storage hangs."""
    return IF_LOST if any(one.taken for one in rejected) else None


def _incomplete(exc: VisioFirmError, added: Placed, rest: Sequence[str]) -> VisioFirmError:
    """The same error, with what became of the files."""
    names, unsent = [Path(path).name for path in rest], [Path(path).name for path in added.unsent]
    detail = exc.detail
    if names:
        total = len(added.paths) + len(names)
        detail += f". {len(added.paths)} of {total} files were added, not these: {_listed(names)}"
    if unsent:
        detail += (
            f". Somebody has already worked on {_listed(unsent)}, which stays in the project; "
            "its file is only on this server and not in the storage yet"
        )
    context = {"added": len(added.paths), "not_added": names[:_NAMED], "not_in_storage": unsent}
    return type(exc)(detail, **{**exc.context, **context})


def _listed(names: Sequence[str]) -> str:
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return ", ".join(names[:5]) + more


class Placed:
    """Files that one caller puts in the project's folder, and what became of each."""

    def __init__(self, repo: ProjectRepository) -> None:
        self.repo = repo
        # What has a record of this caller's making, also when a later file failed.
        self.paths: set[str] = set()
        self.sent: set[str] = set()  # what the storage may have of this caller, whatever became of the record
        self._waits = False  # some of it cannot be deleted there before the next start
        self.unsent: list[str] = []  # those of them that the storage did not get
        self.origins: dict[Path, Path | None] = {}  # where each came from: None if it need not go back
        self.refused: set[Path] = set()
        self._aside: dict[Path, Path] = {}
        self.journal = Journal(repo)

    def announce(self, target: Path, origin: Path | None = None) -> bool:
        """Say that a file will be there; False when there is one, which is not ours then."""
        if target.exists():
            return False
        said = None if origin is None else str(origin.resolve())
        self.journal.note(Line(target=str(target.resolve()), origin=said))
        return True

    def put(self, source: Path, target: Path) -> bool:
        """Move a file there if the name is free on this disk."""
        with room_for("these files"):
            if not (self.announce(target, source) and put_in_place(source, target)):
                return False
        self.origins[target] = source
        return True

    def copy(self, source: Path, target: Path) -> bool:
        """The same for a file that also stays where it is."""
        with room_for("these files"):
            if not self.announce(target):
                return False
            self.origins[target] = None
            copyfile(source, target)  # not its date: the project has it since now
        return True

    def set_aside(self, source: Path) -> None:
        """Take a file away from its upload until this is over."""
        kept = self.journal.path / str(len(self._aside))
        self.journal.note(Line(aside=str(kept), origin=str(source.resolve())))
        put_in_place(source, kept)
        self._aside[kept] = source

    def end(self, *, back: bool, undone: bool = False) -> None:
        """Take away what has no record; ``back`` to its upload, and the project too if it is ``undone``."""
        done = False
        try:
            if undone:
                with suppress(StorageFull):  # it is undone all the same, if nothing stops this too
                    self.journal.note(Line(undone=True))
            has_it = owner(self.repo.root)
            if has_it in (
                None,
                self.repo.project_id,
            ):  # or it was deleted, and another has its name and folder
                done = clear(self.origins, set() if undone else self._recorded(), back=back)
            else:
                done = True
            done = (not back or clear(self._aside, set(), back=True)) and done
            if undone and done:
                self.take_back(self.sent)
                remove_project(self.repo)
            if has_it is None:
                remove_empty(self.repo.root)
            self.take_back(self.sent - media.recorded(self.repo.project_scope, self.sent))
        finally:
            self.journal.close(done=done and not self._waits)

    def take_back(self, paths: Collection[str]) -> None:
        """Take what was sent out of the storage again, or leave it to the next start.

        To be done while its record is there: once that is gone, the name can be another file's.
        """
        gone = set(paths) - media.recorded(self.repo.project_scope, paths, others=True)
        self.sent -= gone
        try:
            if not gone or not take_out(self.repo.root, gone):
                return
        except StorageUnavailable:
            logger.exception("The next start takes these out of the storage: %s", sorted(gone))
        self._waits = True
        with suppress(StorageFull):
            for path in gone:
                self.journal.note(Line(sent=path))

    def _recorded(self) -> set[Path]:
        """Those with a record. Of a name that another server took, the storage has that server's file, not this one."""
        if registry.storage is None:
            return recorded(self.repo, self.origins)
        return {target for target in self.origins if str(target.resolve()) in self.paths}


def owner(root: Path) -> int | None:
    """The id of the project that has this folder now. None when it was deleted: what was put there since is still ours."""
    try:
        return ProjectRepository.open(root).project_id
    except NotFound:
        return None


def clear(origins: Mapping[Path, Path | None], keep: Collection[Path], *, back: bool) -> bool:
    """Take these files away but for those to ``keep``: every one that a record names.

    False when one could not go back into its upload. It is left where it is then, never lost.
    """
    done = True
    for target, origin in origins.items():
        if target in keep or not target.is_file():
            continue
        if back and origin is not None and origin.parent.is_dir():
            try:
                put_in_place(target, origin)
            except OSError:
                logger.exception("Could not put %s back into its upload", target.name)
                done = False
                continue
        target.unlink(missing_ok=True)
    return done


def remove_project(repo: ProjectRepository) -> None:
    """Remove a project whose creation failed; nothing if it is deleted already, as its name can be another's by now.

    Its row is held meanwhile, and goes last: nobody would know of a folder without one. A folder that is another
    project's too, on a disk that takes the two names for one, stays. And all of it while somebody is deleting it.
    """
    with held_for_removal(repo.project_id) as free:
        if not free:
            return
        with suppress(NotFound), repo.project_scope.changing():
            if whose_folder(repo.root.name, repo.root) is None:
                rmtree(repo.root, ignore_errors=True)
            repo.delete()


def remove_empty(root: Path) -> None:
    """Remove the folder of a project that is not there, so that its name is free, unless something is in it."""
    if whose_folder(root.name, root) is not None:
        return
    folders = [path for path in root.rglob("*") if path.is_dir()]
    for folder in sorted(folders, reverse=True):
        with suppress(OSError):
            folder.rmdir()
    with suppress(OSError):
        if [path.name for path in root.iterdir()] == [OWNER_FILE]:
            (root / OWNER_FILE).unlink()
        root.rmdir()


def _require_project(repo: ProjectRepository) -> None:
    """Refused if it was deleted; a deletion that has begun is waited for."""
    with repo.project_scope.changing():
        pass


def _answer(placed: Placed, exc: BaseException, *, whole: bool) -> BaseException:
    """What went wrong, with what became of the files, or that the project went with them."""
    if isinstance(exc, NO_FILES):
        missing = [
            t for t in placed.origins if str(t.resolve()) not in placed.paths and t not in placed.refused
        ]
        return exc if whole else _incomplete(exc, placed, [str(t) for t in missing])
    if isinstance(exc, NotFound) or (isinstance(exc, Exception) and not isinstance(exc, VisioFirmError)):
        try:
            _require_project(placed.repo)  # its folder, or what a row names, went with it
        except NotFound as gone:
            return gone
    return exc


@contextmanager
def placing(repo: ProjectRepository, *, whole: bool = False) -> Iterator[Placed]:
    """Put files in the project's folder and add them. Those that end without a record are removed.

    If it fails, they go back to the upload they came from, so that importing it again takes exactly
    those; with ``whole`` all of them do, and the project goes, as its creation failed. ``NotFound`` when the
    project was deleted meanwhile, whatever that made of the work on it.
    """
    try:
        placed = Placed(repo)
    except BaseException:
        if whole:
            remove_project(repo)
        raise
    try:
        yield placed
        _require_project(repo)
    except BaseException as exc:
        answer = exc
        try:
            answer = _answer(placed, exc, whole=whole)
        finally:
            placed.end(back=True, undone=whole)
        if answer is exc:
            raise
        raise answer from exc
    placed.end(back=False)


def add_images(repo: ProjectRepository, placed: Placed, entries: Sequence[tuple[str, int, int]]) -> list[str]:
    """Add files in the project's folder, as ``(path, width, height)``; the names of those that it already had."""
    before = len(placed.paths)
    try:
        if registry.storage is None:
            placed.paths |= repo.images.add(entries)
        else:
            for entry in entries:
                if repo.images.add([entry]):
                    _send(repo, entry[0], placed)
    finally:
        if count := len(placed.paths) - before:
            events.emit("images.added", project_id=repo.project_id, count=count)
    return [Path(path).name for path, _width, _height in entries if path not in placed.paths]


def add_video(
    repo: ProjectRepository,
    placed: Placed,
    record: VideoRecord,
    times: Sequence[float],
    begins_at: float | None,
) -> int | None:
    """As :func:`add_images`, for one video: its id, or None when its name was taken."""
    video_id = repo.videos.add(record, times, begins_at)
    if video_id is not None:
        _send(repo, record.path, placed, clip=True)
    return video_id


def _send(repo: ProjectRepository, path: str, placed: Placed, *, clip: bool = False) -> None:
    """Upload the file of a record just made. If that fails, the name is free again."""
    placed.paths.add(path)
    if registry.storage is None:
        return
    placed.sent.add(path)
    try:
        stored(path)
        if repo.project.is_archived():  # as a deletion does first: it may have looked for this file already
            raise ProjectArchived("This project was archived meanwhile", project=repo.folder)
    except BaseException:
        placed.take_back([path])
        if media.withdraw(repo.project_scope, path, clip=clip):
            placed.paths.discard(path)
        else:
            placed.unsent.append(path)
        raise
    with suppress(StorageFull):  # the storage is asked then, should this be stopped
        placed.journal.note(Line(sent=path))
