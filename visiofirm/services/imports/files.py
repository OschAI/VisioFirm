"""Which files of an upload hold annotations, by their names."""

from __future__ import annotations

from pathlib import Path

ANNOTATION_SUFFIXES = {".json", ".names", ".yaml", ".yml", ".txt", ".xml"}
ARCHIVE_SUFFIXES = {".zip", ".tar"}
# Where label PNGs sit beside a semantic dataset's images: VisioFirm's own
# export and Pascal VOC's ``SegmentationClass``. They are annotations, not images.
LABEL_FOLDERS = {"labels", "masks", "segmentationclass"}


def is_label_png(relative: Path) -> bool:
    """A PNG under a label folder of an upload: a semantic label map, not an image."""
    return relative.suffix.lower() == ".png" and any(p.lower() in LABEL_FOLDERS for p in relative.parts[:-1])
