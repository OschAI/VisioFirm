"""Promptable segmentation backends.

VisioFirm asks exactly one thing of a segmentation model: given an image and a
set of boxes, return one binary mask per box.  That contract is currently
pinned to ``ultralytics.SAM`` inside two unrelated modules, so swapping or
comparing models means editing both.

A small registry keeps call sites model-agnostic.  It also makes room for
backends that *cannot* be hard dependencies of a PyPI package -- research
models installed from git, for instance -- by registering them only when their
imports resolve, so ``pip install visiofirm`` stays self-contained.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import numpy as np
from PIL import Image

from visiofirm.domain import BBox
from visiofirm.errors import InferenceFailed
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.registry import Segmenter

logger = logging.getLogger(__name__)


class UltralyticsSAMSegmenter(Segmenter):
    name = "sam2"

    """Box-prompted SAM 2.1.

    Precision comes from :class:`DevicePolicy` rather than a hard-coded
    bfloat16 autocast, which was a measurable pessimisation on pre-Ampere
    consumer GPUs.
    """

    def __init__(
        self,
        *,
        weights: str = "sam2.1_t.pt",
        device: str = "auto",
        verbose: bool = False,
    ) -> None:
        from ultralytics import SAM

        from visiofirm.utils.downloader import get_or_download_model

        self.policy = DevicePolicy.resolve(device)
        self.verbose = verbose
        self.weights = weights
        try:
            self._model = SAM(get_or_download_model(weights))
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed(f"Could not load SAM weights {weights!r}", cause=str(exc)) from exc
        logger.info("SAM backend ready on %s", self.policy.describe())

    def segment(self, image: Image.Image, boxes: Sequence[BBox]) -> np.ndarray:
        if not boxes:
            return self._empty(image)

        prompts = [[int(round(v)) for v in box.xyxy] for box in boxes]
        try:
            with self.policy.inference():
                results = self._model.predict(
                    image, bboxes=prompts, device=self.policy.device, verbose=self.verbose
                )
        except Exception as exc:  # noqa: BLE001
            raise InferenceFailed("SAM inference failed", prompts=len(prompts), cause=str(exc)) from exc

        width, height = image.size
        if not results or results[0].masks is None or len(results[0].masks.data) == 0:
            return np.zeros((len(prompts), height, width), dtype=np.float32)
        return results[0].masks.data.cpu().numpy().astype(np.float32)

    def encode(self, image: Image.Image) -> object:
        # Ultralytics re-encodes on every predict, so there is nothing to keep
        # but the image: slower per click than EfficientSAM3, but it answers.
        return image.convert("RGB")

    def prompt(
        self,
        encoded: object,
        points: Sequence[tuple[float, float]] = (),
        labels: Sequence[int] = (),
        box: tuple[float, float, float, float] | None = None,
        *,
        multimask: bool = True,
    ) -> tuple[np.ndarray, np.ndarray]:
        if not isinstance(encoded, Image.Image):
            raise InferenceFailed("SAM 2.1 was given an encoding it did not make")
        try:
            with self.policy.inference():
                results = self._model.predict(
                    encoded,
                    device=self.policy.device,
                    verbose=self.verbose,
                    # Nested once: every point belongs to the one object.
                    points=[[[float(x), float(y)] for x, y in points]] if points else None,
                    labels=[[int(label) for label in labels]] if points else None,
                    bboxes=[[float(v) for v in box]] if box is not None else None,
                )
        except Exception as exc:  # noqa: BLE001
            raise InferenceFailed("SAM inference failed", cause=str(exc)) from exc
        width, height = encoded.size
        if not results or results[0].masks is None or len(results[0].masks.data) == 0:
            return np.zeros((0, height, width), dtype=bool), np.zeros(0, dtype=np.float32)
        masks = results[0].masks.data.cpu().numpy() > 0.5
        scores = results[0].boxes.conf.cpu().numpy() if results[0].boxes is not None else np.ones(len(masks))
        return masks, np.asarray(scores, dtype=np.float32).reshape(-1)

    def close(self) -> None:
        self._model = None
        self.policy.release()
