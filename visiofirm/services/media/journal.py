"""What one caller puts in a project's folder, written down before it is there.

A process that is killed cannot take away what it put there. Its journal stays, and tells the next start which
files are the killed one's: see :mod:`visiofirm.services.media.broken_off`.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from pydantic import BaseModel, ValidationError

from visiofirm.config import get_settings
from visiofirm.core.scratch import WorkingFolder, room_for
from visiofirm.db.engine import after_commit
from visiofirm.db.repository import ProjectRepository

KIND = "placing"
_FILE = "journal"


class Line(BaseModel):
    """One of these is said at a time, and ``origin`` with a file."""

    target: str | None = None  # a file about to be there
    origin: str | None = None  # where it comes from: None if it is sent directly, or stays where it is too
    aside: str | None = None  # a file about to be kept in the journal's own folder
    sent: str | None = None  # a file of ours that the object storage has
    target_fps: float | None = None  # at which rate the frames of the videos are to be worked on
    undone: bool = False  # the project is being removed, as its creation failed


class Project(BaseModel):
    project_id: int
    root: str


class Journal:
    def __init__(self, repo: ProjectRepository) -> None:
        with room_for("these files"):
            self._folder = WorkingFolder(KIND)
            self.path = self._folder.path
            # Without a buffer: a line that found no room is not tried again with the next.
            self._file = (self.path / _FILE).open("wb", buffering=0)
            self._write(Project(project_id=repo.project_id, root=str(repo.root.resolve())))

    def note(self, line: Line) -> None:
        """``StorageFull`` when there is no room for it: nothing may be placed then."""
        with room_for("these files"):
            self._write(line)

    def _write(self, line: BaseModel) -> None:
        self._file.write(f"\n{line.model_dump_json(exclude_defaults=True)}".encode())

    def close(self, *, done: bool) -> None:
        """Forget it once the records are stored, or leave it to the next start with what is not done."""
        self._file.close()
        if done:
            after_commit(self._forget)
        else:
            self._folder.leave()

    def _forget(self) -> None:
        (self.path / _FILE).unlink()  # first, so that nobody finds half a journal
        self._folder.close()


def read(folder: Path) -> tuple[Project, list[Line]] | None:
    """What a journal says; None when its process died before it said anything."""
    try:
        _, first, *rest = (folder / _FILE).read_text(encoding="utf-8", errors="replace").split("\n")
        project = Project.model_validate_json(first)
    except (FileNotFoundError, ValueError):
        return None
    return project, list(_lines(rest))


def _lines(written: list[str]) -> Iterator[Line]:
    for line in written:
        try:
            yield Line.model_validate_json(line)
        except ValidationError:  # cut off: what it was about had not begun
            continue


def in_work(besides: list[Path]) -> set[str]:
    """The files that processes still alive are placing: those of all journals but these."""
    folders = {found.parent for found in (get_settings().tmp_dir / KIND).glob(f"*/{_FILE}")} - set(besides)
    return {line.target for folder in folders for line in (read(folder) or (None, []))[1] if line.target}
