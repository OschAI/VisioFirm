"""What every promptable segmentation model answers, and loading one by name. No torch before that."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from PIL import Image

from visiofirm.core.arrays import Floats, Truths
from visiofirm.domain import BBox
from visiofirm.errors import ModelUnavailable, ValidationFailed
from visiofirm.inference.failures import loading
from visiofirm.inference.registry import INFERENCE_HINT, SEGMENTERS, resolve


class Segmenter(Protocol):
    name: str

    def segment(self, image: Image.Image, boxes: Sequence[BBox]) -> Truths:
        """One mask per box, ``(boxes, height, width)``."""

    def encode(self, image: Image.Image) -> object:
        """Prepare an RGB picture for any number of :meth:`prompt`; what comes back is the model's own."""

    def prompt(
        self,
        encoded: object,
        points: Sequence[tuple[float, float]],
        labels: Sequence[int],
        box: tuple[float, float, float, float] | None,
        *,
        multimask: bool = True,
    ) -> tuple[Truths, Floats]:
        """Masks and their scores for clicks (label 1 keep, 0 exclude) and/or a box.

        Several for an ambiguous prompt -- a single click could mean a part
        or the whole -- and the caller picks.
        """

    def close(self) -> None: ...


def load_segmenter(name: str = "auto", *, device: str = "auto") -> Segmenter:
    """A backend by its name in the catalogue, or the best installed one for ``auto``."""
    name = resolve(name)
    spec = next((spec for spec in SEGMENTERS if spec.name == name), None)
    if spec is None:
        raise ValidationFailed(
            f"Unknown segmentation backend {name!r}", known=[spec.name for spec in SEGMENTERS]
        )
    if spec.missing:
        raise ModelUnavailable(
            f"Backend {name!r} is unavailable; install its dependencies",
            missing=spec.missing,
            hint=INFERENCE_HINT if "torch" in spec.missing else None,
        )
    with loading("SAM 2.1" if name == "sam2" else "EfficientSAM3"):
        if name == "sam2":
            from visiofirm.inference.sam2 import Sam2Segmenter

            return Sam2Segmenter(device=device)
        from visiofirm.inference.efficientsam3 import EfficientSAM3Segmenter

        return EfficientSAM3Segmenter(device=device)
