"""What a process that was killed while it put files in a project's folder left there."""

from __future__ import annotations

import logging
from pathlib import Path
from shutil import rmtree

from visiofirm.core.scratch import left_over
from visiofirm.db import media
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound
from visiofirm.plugins import registry
from visiofirm.services.media import journal, placing
from visiofirm.storage import is_stored, stored, take_out

logger = logging.getLogger(__name__)


def settle() -> None:
    """End what killed processes had begun: a file with a record stays, any other goes back to its upload.

    Only files named in their journals are touched, and none in the folder of a project that is not the one a
    journal is of, though it has the same name. What cannot be settled now, as the object storage does not
    answer, is left to the next start.
    """
    with left_over(journal.KIND) as folders:
        in_work = journal.in_work(folders)
        for folder in folders:
            try:
                if _settled(folder, in_work):
                    rmtree(folder, ignore_errors=True)
            except Exception:
                logger.exception("Could not settle what a stopped process left in a project; see %s", folder)


def _settled(folder: Path, in_work: set[str]) -> bool:
    if (found := journal.read(folder)) is None:
        return True
    project, lines = found
    repo = ProjectRepository(project.project_id, project.root)
    aside = {Path(line.aside): _path(line.origin) for line in lines if line.aside}
    done = placing.clear(aside, set(), back=True)
    if placing.owner(repo.root) not in (None, project.project_id):
        return _taken_back(repo, lines, in_work) and done
    placed = {Path(line.target): _path(line.origin) for line in lines if line.target}
    ours = {target: origin for target, origin in placed.items() if str(target) not in in_work}
    is_there = _is_there(repo)
    undone = is_there and any(line.undone for line in lines)
    recorded = set() if undone else placing.recorded(repo, ours)
    done = placing.clear(ours, recorded, back=True) and done and len(ours) == len(placed)
    if undone:
        if done:
            placing.remove_project(repo)
    elif is_there:
        if registry.storage is not None:
            _send(recorded - {Path(line.sent) for line in lines if line.sent})
        _register_frames(repo, recorded, next((line.target_fps for line in lines if line.target_fps), None))
    else:
        placing.remove_empty(repo.root)
    return _taken_back(repo, lines, in_work) and done


def _taken_back(repo: ProjectRepository, lines: list[journal.Line], in_work: set[str]) -> bool:
    """What was sent and has no record goes from the object storage; False if some of it has to wait."""
    sent = {line.sent for line in lines if line.sent}
    gone = sent - media.recorded(None, sent)
    return not take_out(repo.root, gone - in_work) and not gone & in_work


def _path(origin: str | None) -> Path | None:
    return None if origin is None else Path(origin)


def _is_there(repo: ProjectRepository) -> bool:
    try:
        repo.project.info()
    except NotFound:
        return False
    return True


def _send(targets: set[Path]) -> None:
    """Of a record that was made, the storage may lack the file. One it has may be another server's."""
    for target in targets:
        if target.is_file():
            if is_stored(target):
                target.unlink()
            else:
                stored(target)


def _register_frames(repo: ProjectRepository, recorded: set[Path], target_fps: float | None) -> None:
    for video in repo.videos.all():
        if target_fps and Path(video.path) in recorded and not repo.videos.frames(video.video_id):
            repo.videos.register_frames(video.video_id, target_fps=target_fps)
