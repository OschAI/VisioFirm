"""Models that need no weights, put in the place of the real ones where a run loads them."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence

import numpy as np
import pytest
from PIL import Image

from visiofirm.domain import BBox
from visiofirm.inference import detection
from visiofirm.inference.detection import Detector, Found
from visiofirm.inference.ocr import engines
from visiofirm.inference.ocr.reading import TextReader


class FakeDetector:
    """Finds the same in every picture."""

    def __init__(self, *found: Found) -> None:
        self.found = found
        self.draws_masks = any(one.mask is not None for one in found)
        self.finds_joints = any(one.joints for one in found)

    def detect(self, image: Image.Image, labels: Sequence[str], threshold: float) -> list[Found]:
        return list(self.found)

    def close(self) -> None: ...


class FakeReader:
    """What a reader is besides its ``read``."""

    name = "rapidocr"

    def close(self) -> None: ...


def seen(
    label: str,
    score: float,
    corners: Iterable[float] = (1, 1, 9, 9),
    mask: np.ndarray | None = None,
    **more: object,
) -> Found:
    left, top, right, bottom = corners
    return Found(label, score, BBox(left, top, right - left, bottom - top), mask=mask, **more)


def detect_with(
    patch: pytest.MonkeyPatch, *found: Found, load: Callable[..., Detector] | None = None
) -> None:
    patch.setattr(detection, "load_detector", load or (lambda name, *, device: FakeDetector(*found)))


def read_with(patch: pytest.MonkeyPatch, reader: TextReader) -> None:
    patch.setattr(engines, "resolve_ocr", lambda name: name)
    patch.setattr(engines, "load_engine", lambda name: reader)
