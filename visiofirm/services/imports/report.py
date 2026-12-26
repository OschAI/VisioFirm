"""What an import could not use, and why.

A dataset can ship files that are not annotations for this project: COCO's
``captions_*.json`` beside its boxes, a YOLO ``data.yaml`` without names, a
malformed JSON file.  None of them stops an import: unusable entries are
counted with a reason and reported once per file.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping, Sequence

from visiofirm.core.fields import readable_text
from visiofirm.schema.class_names import fault_of
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services.class_policy import ClassLock

logger = logging.getLogger(__name__)

# Why an annotation entry or file was skipped. Short, because they are shown
# to people and grouped in one warning per file.
NO_CATEGORY = "no category_id"
NO_IMAGE_ID = "no image_id"
MALFORMED = "malformed annotation"
NO_GEOMETRY = "no geometry"
BAD_GEOMETRY = "bad geometry"
NO_CLASS = "no matching class"
NO_MATCHING_IMAGE = "image not in the project"
TURNED = "rotation of a box"
_TOLD = 10  # reasons or classes in one line
PAST_THE_END = "past the end of the video"


def counted(counts: Mapping[str, int]) -> str:
    """``no category_id: 25014, no geometry: 12``, in words a person reads."""
    return ", ".join(f"{reason}: {count}" for reason, count in counts.items() if count)


def _first(told: Sequence[str]) -> str:
    """The first of them, as a file can have any number."""
    more = f" and {len(told) - _TOLD:,} more" if len(told) > _TOLD else ""
    return ", ".join(told[:_TOLD]) + more


def described(counts: Mapping[str, int], total: int, *, captions: bool = False) -> str:
    """One sentence for a person: how many entries were skipped and why."""
    skipped = sum(counts.values())
    entry = "entry" if skipped == 1 else "entries"
    reasons = {reason: count for reason, count in counts.items() if count}
    if captions and reasons.keys() == {NO_CATEGORY}:
        return f"{skipped:,} caption {entry} skipped, no categories"
    breakdown = ", ".join(f"{reason}: {count:,}" for reason, count in reasons.items())
    of_all = "" if skipped >= total else f" of {total:,}"
    return f"{skipped:,}{of_all} {entry} skipped ({breakdown})"


def named_together(files: Sequence[str]) -> str:
    return files[0] if len(files) == 1 else f"{files[0]} and {len(files) - 1:,} more"


class Report:
    """What people are told of an import, and the log with them: a line per file and kind of loss."""

    def __init__(self, rejected: list[RejectedFile] | None = None) -> None:
        self.rejected = rejected if rejected is not None else []
        self.unnamed: dict[str, int] = {}
        """By file, how many of its texts had no class of the project."""

        self.unlisted: dict[str, Counter[str]] = {}
        """By class that the project has not, how many entries of each file were left out for it."""

        self._useless: dict[str, Mapping[str, int]] = {}
        """The same of those that nothing was kept of, and why."""

        self._partly: dict[frozenset[str], dict[str, Mapping[str, int]]] = {}
        """What was left out of annotations that were kept, by file: files that lack the same are told together."""

    def close(self, first_class: str) -> None:
        """Say what is said once for all files of an import: some formats have a file for each picture."""
        if self._useless:
            counts = Counter[str]()
            for of_file in self._useless.values():
                counts.update(of_file)
            self._say(named_together(list(self._useless)), described(counts, counts.total()))
        for of_files in self._partly.values():
            counts = Counter[str]()
            for of_file in of_files.values():
                counts.update(of_file)
            left_out = _first([f"{reason}: {count}" for reason, count in counts.items()])
            self.noted(named_together(list(of_files)), f"imported without what cannot be stored: {left_out}")
        if self.unnamed:
            count = sum(self.unnamed.values())
            texts = (
                "text without a class of the project was"
                if count == 1
                else "texts without a class of the project were"
            )
            self.noted(
                named_together(list(self.unnamed)), f"{count:,} {texts} given its first, {first_class!r}"
            )

    def tell_unlisted(self, lock: ClassLock) -> None:
        """Name the classes that a locked class list has not: whoever imports cannot add them."""
        files = list(dict.fromkeys(name for of_class in self.unlisted.values() for name in of_class))
        classes = ", ".join(f"{name} ({of_class.total():,})" for name, of_class in self.unlisted.items())
        ask = (
            f" You can ask for them in the project's settings: {lock.decided_by} decide." if lock.ask else ""
        )
        self.noted(
            named_together(files),
            f"{lock.reason} Not in it, and left out with their annotations: {classes}.{ask}",
        )

    def tell_unknown(self) -> None:
        """Name the classes that the project has not, and those that no class can be called."""
        unknown = {name: of_class for name, of_class in self.unlisted.items() if fault_of(name) is None}
        for name, of_class in self.unlisted.items():
            if name not in unknown:
                files = named_together(list(of_class))
                self.noted(files, f"{fault_of(name)}. {of_class.total():,} left out with this class")
        if unknown:
            holders = list(dict.fromkeys(file for of_class in unknown.values() for file in of_class))
            told = [f"{name} ({of_class.total():,})" for name, of_class in unknown.items()]
            self.noted(
                named_together(holders),
                f"classes that the project does not have, left out with their annotations: {_first(told)}",
            )

    def _say(self, filename: str, reason: str) -> RejectedFile:
        """What people are told, for the log too: neither can hold every character that a file has."""
        told = RejectedFile(filename=readable_text(filename), reason=readable_text(reason))
        self.rejected.append(told)
        return told

    def refused(self, filename: str, reason: str) -> None:
        """A whole file that is not annotations this import can use."""
        told = self._say(filename, reason)
        logger.warning("%s: ignored (%s)", told.filename, told.reason)

    def skipped(
        self,
        filename: str,
        counts: Mapping[str, int],
        kept: int,
        *,
        entries: str = "annotations",
        captions: bool = False,
        one_of_many: bool = False,
    ) -> None:
        """Log the file's skipped entries once, and name the file if nothing was kept of it."""
        skipped = sum(counts.values())
        if not skipped:
            return
        total = skipped + kept
        filename = readable_text(filename)
        logger.warning("%s: skipped %d of %d %s (%s)", filename, skipped, total, entries, counted(counts))
        if not kept and one_of_many:
            self._useless[filename] = counts
        elif not kept:
            self._say(filename, described(counts, total, captions=captions))

    def left_out(self, filename: str, counts: Mapping[str, int]) -> None:
        """What of a file's annotations could not be stored, though they were imported."""
        if counts:
            self._partly.setdefault(frozenset(counts), {})[filename] = counts

    def noted(self, filename: str, note: str) -> None:
        told = self._say(filename, note)
        logger.warning("%s: %s", told.filename, told.reason)
