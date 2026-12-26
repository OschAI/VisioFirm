"""What the annotation files of an upload hold, before it is imported and there is a project to compare with."""

from __future__ import annotations

from collections.abc import Collection
from functools import partial
from pathlib import Path, PurePosixPath

from visiofirm.config import VALID_IMAGE_EXTENSIONS
from visiofirm.core.fields import readable_text
from visiofirm.core.scratch import WorkingFolder
from visiofirm.schemas.uploads import AnnotationSummary, IgnoredAnnotationFile
from visiofirm.services.exports.picture_names import LIST
from visiofirm.services.imports import coco, yolo
from visiofirm.services.imports.archive import BROKEN, fault_in, unpack_into
from visiofirm.services.imports.files import ARCHIVE_SUFFIXES, is_label_png
from visiofirm.services.imports.found_classes import FoundClasses
from visiofirm.services.imports.names import NameMatcher
from visiofirm.services.imports.reading import refusing
from visiofirm.services.imports.recognise import recognise
from visiofirm.services.imports.report import Report, described, named_together

# Those looked for, with what people call them. Which of them an import reads depends on the project's task.
_LATER = {
    "LABEL_STUDIO": "Label Studio",
    "LABELME": "LabelMe",
    "CVAT_XML": "XML",
    "DOTA": "DOTA",
    "MASK": "semantic masks",
}
_FORMATS = _LATER.keys() | {"COCO", "YOLO"}
_PICTURES = {suffix.lower() for suffix in VALID_IMAGE_EXTENSIONS}
_READ = {".json", ".yaml", ".yml", ".names"}  # and a classes.txt; of the rest of an archive the names do


def summary_of(folder: Path, classes: list[str]) -> AnnotationSummary:
    """Which of ``classes`` the COCO and YOLO files' are, what could not be used of them, and which others came.

    Archives are looked into as well. Only the files with lists of classes or objects are unpacked, to a folder
    that goes at once.
    """
    look = _Look(classes)
    with WorkingFolder() as scratch:
        for number, path in enumerate(sorted(path for path in folder.iterdir() if path.is_file())):
            if path.suffix.lower() in ARCHIVE_SUFFIXES:
                look.into(path, scratch.path / str(number))
            else:
                look.at(path, Path(path.name), path.name)
    return look.found()


class _Look:
    def __init__(self, classes: list[str]) -> None:
        self._names = NameMatcher(classes)
        self._summary = AnnotationSummary()
        self._report = Report()
        self._classes = FoundClasses()
        self._later: dict[str, list[str]] = {}
        self._pictures: set[str] = set()
        self._labels: set[str] = set()
        """Of the texts that are not empty, what the picture of each would be called without its ending."""

    def into(self, archive: Path, scratch: Path) -> None:
        """Look at what an archive has, as the import will unpack it."""

        def wanted(member: PurePosixPath, size: int) -> bool:
            return self._notes(member, size, readable_text(f"{archive.name}/{member}"))

        try:
            unpack_into(archive, scratch, wanted=wanted)
        except BROKEN as exc:
            self._refuse(archive.name, fault_in(exc))
            return
        for path in sorted(path for path in scratch.rglob("*") if path.is_file()):
            relative = path.relative_to(scratch)
            self.at(path, relative, readable_text(f"{archive.name}/{relative.as_posix()}"))

    def _notes(self, member: PurePosixPath, size: int, shown: str) -> bool:
        """Note what a member's name says already; whether what is in it is to be read too."""
        from visiofirm.services.responses.sidecars import is_meta_file

        name, suffix = member.name, member.suffix.lower()
        if name == LIST or is_meta_file(Path(member)):
            return False
        if suffix in _PICTURES:
            if is_label_png(Path(member)):
                self._later.setdefault("MASK", []).append(shown)
            else:
                self._pictures.add(member.stem)
        elif suffix == ".xml":
            self._later.setdefault("CVAT_XML", []).append(shown)
        elif suffix == ".txt" and name.lower() != "classes.txt" and size:
            self._labels.add(member.stem)
        return suffix in _READ or name.lower() == "classes.txt"

    def at(self, path: Path, relative: Path, shown: str) -> None:
        """Look at a file, which people are told of as ``shown``."""
        from visiofirm.services.responses.sidecars import is_meta_file

        if is_meta_file(relative):
            return
        if relative.suffix.lower() in _PICTURES:
            self._pictures.add(relative.stem)
        with refusing(partial(self._refuse, shown)):
            found = recognise(path, relative, _FORMATS)
            if found in _LATER:
                self._later.setdefault(found, []).append(shown)
            elif found == "COCO":
                self._add_coco(path, shown)
            elif yolo.has_names(path):
                listed = yolo.read_names(path)
                self._summary.yolo_files.append(shown)
                self._classes.add(listed[index] for index in sorted(listed))
                self._add_classes(listed.values())
            elif found == "YOLO" and path.stat().st_size:
                self._labels.add(relative.stem)

    def found(self) -> AnnotationSummary:
        summary = self._summary
        summary.classes = self._classes.listed()
        if summary.yolo_files:
            summary.annotated_images += len(self._labels & self._pictures)
        summary.ignored_files += [_named(_LATER[key], files) for key, files in self._later.items()]
        return summary

    def _refuse(self, filename: str, reason: str) -> None:
        self._report.refused(filename, reason)
        self._summary.ignored_files.append(
            IgnoredAnnotationFile(filename=filename, reason=readable_text(reason))
        )

    def _add_classes(self, found: Collection[str]) -> None:
        labels = self._names.among(found)
        self._summary.class_mapping |= {name: labels.match(name) for name in found}

    def _add_coco(self, path: Path, shown: str) -> None:
        held = coco.read_file(path)
        skipped, used, images = dict(held.skipped), [], set()
        self._classes.add(held.categories.values())
        for name, entry in held:
            if problem := coco.geometry_problem(entry):
                skipped[problem] = skipped.get(problem, 0) + 1
                continue
            used.append(held.category(entry))
            self._classes.see(used[-1], entry.get("attributes"))
            if name:
                images.add(repr(entry["image_id"]))
        labels = self._names.among(held.categories.values())
        summary = self._summary
        summary.class_mapping |= {name: labels.match(name) for name in used}
        summary.annotated_images += len(images)
        if used or not held.total:
            summary.coco_files.append(shown)
        if skipped:
            self._report.skipped(shown, skipped, len(used), captions=held.captions)
            summary.ignored_files.append(
                IgnoredAnnotationFile(
                    filename=shown,
                    reason=described(skipped, held.total, captions=held.captions),
                    skipped=sum(skipped.values()),
                    total=held.total,
                )
            )


def _named(title: str, files: list[str]) -> IgnoredAnnotationFile:
    return IgnoredAnnotationFile(
        filename=named_together(files),
        reason=f"{title}: not shown before the import, which reads it if the project's task takes this format",
    )
