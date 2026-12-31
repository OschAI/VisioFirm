"""Which files are pictures, and how large they are."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from visiofirm.core.pictures import UNREADABLE, upright_size, why_unreadable

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Measured:
    """``(absolute_path, width, height)`` of each readable image as it is seen, and why each of the others is none."""

    images: list[tuple[str, int, int]] = field(default_factory=list)
    refused: dict[Path, str] = field(default_factory=dict)


def measure(paths: Iterable[str | Path]) -> Measured:
    measured = Measured()
    for path in paths:
        try:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                width, height = upright_size(image)
        except UNREADABLE as exc:
            reason = measured.refused[Path(path)] = why_unreadable(exc)
            logger.warning("Skipping %s: %s (%s)", path, reason, exc)
            continue
        measured.images.append((str(Path(path).resolve()), width, height))
    return measured
