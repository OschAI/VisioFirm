"""Importing files of annotations into a project: recognise, read, report, store."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import suppress
from functools import partial
from pathlib import Path

from visiofirm.config import VALID_IMAGE_EXTENSIONS
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import NotFound
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services.class_policy import lock_now
from visiofirm.services.exports.picture_names import LIST
from visiofirm.services.imports.cvat import read_videos
from visiofirm.services.imports.files import ANNOTATION_SUFFIXES, is_label_png
from visiofirm.services.imports.names import NameMatcher
from visiofirm.services.imports.reading import Reading, Target, refusing, tell
from visiofirm.services.imports.recognise import readable, recognise
from visiofirm.services.imports.report import Report, named_together
from visiofirm.services.imports.since import ClassesSince
from visiofirm.services.imports.store import store_empty, store_objects, store_tracks
from visiofirm.services.imports.table import READERS, reader_of
from visiofirm.services.imports.values import Unreadable, rows_of
from visiofirm.services.imports.whose import Pictures
from visiofirm.services.media import sizes_before
from visiofirm.services.media.frames_in_file import frames_in_file

logger = logging.getLogger(__name__)


def import_annotations(
    repo: ProjectRepository, source_dir: str | Path, *, rejected: list[RejectedFile] | None = None
) -> int:
    """Attach every annotation file under ``source_dir`` to matching images.

    Returns the number of images that received annotations. They go to the
    task ``repo`` is bound to, else the first: only that task's work on a
    matched image is replaced.

    Files or entries that cannot be used are skipped with one summary warning
    per file; wholly ignored annotation files are appended to ``rejected`` when
    given.
    """
    task = repo.tasks.current()
    repo = repo.for_task(task)
    if not task.type.importers:
        logger.info("%s tasks do not import from dataset files; skipping", task.type.label)
        return 0
    if repo.setup_type.media != "video":
        sizes_before.settle(repo.project_id)
    classes = ClassesSince(repo)
    target = Target(
        folder=Path(source_dir),
        kind=task.type,
        classes=classes.names,
        schemas=classes.schemas,
        names=NameMatcher(classes.names),
        pictures=Pictures(repo.images.all(), names_told(Path(source_dir)), _pictures_in(Path(source_dir)))
        if repo.setup_type.media != "video"
        else Pictures(()),
    )
    report = Report(rejected)
    if repo.setup_type.media == "video":
        return _import_videos(repo, target, report, classes)
    if not target.pictures:
        return 0
    found: dict[int, list[Annotation]] = {}
    empty: set[int] = set()
    for reading in _read(target, report):
        tell(reading, report)
        empty |= reading.empty
        if task.type.kind is AnnotationKind.MASK:  # an image has one label map
            found |= reading.found
            continue
        for image_id, objects in reading.found.items():
            found.setdefault(image_id, []).extend(objects)
    report.close(classes.names[0] if classes.names else "")
    _tell_unlisted(repo, report)
    stored = store_objects(repo, found, target.folder.name, classes) if found else 0
    store_empty(repo, empty - found.keys())
    classes.tell(report)
    logger.info("Imported annotations for %d images", stored)
    return stored


def _tell_unlisted(repo: ProjectRepository, report: Report) -> None:
    if not report.unlisted:
        return
    if lock := lock_now(repo):
        report.tell_unlisted(lock)
    else:
        report.tell_unknown()


def names_told(folder: Path) -> dict[str, str]:
    """What the lists of picture names in our own exports say: a name in the archive, and the picture's."""
    found: dict[str, str] = {}
    for path in sorted(folder.rglob(LIST)):
        with suppress(Unreadable, ValueError):
            for line in rows_of(path):
                name, tab, picture = line.partition("\t")
                if tab:
                    found[str(json.loads(f'"{name}"'))] = str(json.loads(f'"{picture}"'))
    return found


def _pictures_in(folder: Path) -> list[str]:
    """The pictures that lie in an upload, by name."""
    suffixes = {suffix.lower() for suffix in VALID_IMAGE_EXTENSIONS}
    found = (path.relative_to(folder) for path in folder.rglob("*") if path.suffix.lower() in suffixes)
    return [path.name for path in found if not is_label_png(path)]


def _files(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob("*") if path.is_file() and path.name != LIST)


def _read(target: Target, report: Report) -> Iterator[Reading]:
    """Every file of the folder that holds annotations, format by format."""
    formats = readable(target.kind)
    by_format: dict[str, list[Path]] = {}
    for path in _files(target.folder):
        relative = path.relative_to(target.folder)
        with refusing(partial(report.refused, relative.as_posix())):
            if key := recognise(path, relative, formats):
                by_format.setdefault(key, []).append(path)
    for key in READERS:
        if key in by_format:
            yield from _of_format(key, by_format[key], target)


def _of_format(key: str, files: list[Path], target: Target) -> Iterator[Reading]:
    """What the format's reader gives; the files that it did not come to are refused with the reason."""
    reasons: list[str] = []
    done: set[str] = set()
    with refusing(reasons.append):
        for reading in reader_of(key, target.kind)(files, target):
            done.add(reading.filename)
            yield reading
    for reason in reasons:
        for filename in (path.relative_to(target.folder).as_posix() for path in files):
            if filename not in done:
                yield Reading(filename, target, target.names, refused=reason)


def _import_videos(repo: ProjectRepository, target: Target, report: Report, classes: ClassesSince) -> int:
    """CVAT's tracks into a project of videos; how many frames received annotations."""
    if "CVAT_XML" not in target.kind.importers:
        logger.info("%s tasks do not import CVAT video tracks; skipping", target.kind.label)
        return 0
    given = [path for path in _files(target.folder) if path.suffix.lower() in ANNOTATION_SUFFIXES]
    files = [path for path in given if path.suffix.lower() == ".xml"]
    if others := [path.relative_to(target.folder).as_posix() for path in given if path not in files]:
        report.refused(named_together(others), "annotations of videos are imported from CVAT XML only")
    if not files:
        return 0
    frames_of = partial(frames_in_file, repo, numbers=())
    touched: set[int] = set()
    for reading in read_videos(files, target, repo.videos.all(), frames_of):
        if reading.video is not None:
            try:
                touched |= store_tracks(repo, reading.video.video_id, reading.tracks, classes)
            except NotFound:
                reading.refused = "the video was deleted while the file was read"
        tell(reading, report)
    report.close("")
    _tell_unlisted(repo, report)
    classes.tell(report)
    logger.info("Imported CVAT video annotations for %d frames", len(touched))
    return len(touched)
