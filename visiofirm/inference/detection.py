"""What every detector answers, and which one a name stands for. No torch: that comes with the model."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image

from visiofirm.core.arrays import Truths
from visiofirm.domain import BBox
from visiofirm.inference.failures import loading
from visiofirm.inference.registry import DETECTORS


@dataclass(frozen=True, slots=True)
class Found:
    """One object, in pixels of the picture."""

    label: str  # one of those asked for
    score: float
    box: BBox
    # An oriented model's box as it is before it is turned about its middle, and by how many degrees.
    turned: tuple[BBox, float] | None = None
    mask: Truths | None = None  # the size of the picture
    joints: tuple[tuple[float, float, float], ...] = ()  # x, y and how sure, from 0 to 1


class Detector(Protocol):
    # Whether its answers carry a mask; those of the others come from a segmenter.
    draws_masks: bool
    finds_joints: bool

    def detect(self, image: Image.Image, labels: Sequence[str], threshold: float) -> list[Found]:
        """The objects of an RGB picture that ``labels`` name, each at least ``threshold`` sure."""

    def close(self) -> None: ...


# The sizes of Grounding DINO, which finds whatever a few words describe.
OPEN_VOCABULARY = {
    "tiny": "IDEA-Research/grounding-dino-tiny",
    "base": "IDEA-Research/grounding-dino-base",
}


def load_detector(name: str, *, device: str = "auto") -> Detector:
    """Grounding DINO by its size, RT-DETRv2 by its short name, anything else as a YOLO weight."""
    with loading(f"Grounding DINO {name}" if name in OPEN_VOCABULARY else Path(name).name):
        if name in OPEN_VOCABULARY:
            from visiofirm.inference.grounding_dino import GroundingDino

            return GroundingDino(OPEN_VOCABULARY[name], device=device)
        if name in DETECTORS:
            from visiofirm.inference.rtdetr import RTDetr

            return RTDetr(DETECTORS[name], device=device)
        from visiofirm.inference.yolo import YoloDetector

        return YoloDetector(name, device=device)
