"""Promptable segmentation with SAM 2.1, through ``transformers``.

VisioFirm asks two things of a segmentation model: masks for a set of boxes
(pre-annotation), and masks for clicks on an image someone is looking at
(click-to-segment). The second is latency-bound, so the image is encoded once
by :meth:`Sam2Segmenter.encode` and every click reuses that encoding: on a CPU
the encoding takes under a second and each click about 30 ms after it.

``transformers`` also ships a ``mask-generation`` pipeline for SAM, but it
segments *everything* on a grid of points (33 s per image on the same CPU) and
takes no prompt, so it suits neither use.

The weights are Meta's Apache-2.0 SAM 2.1 checkpoints on the Hugging Face Hub.
The Ultralytics weight names VisioFirm used to take (``sam2.1_t.pt`` …) still
work and map onto the same checkpoints.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import torch
from PIL import Image
from transformers import Sam2Model, Sam2Processor

from visiofirm.domain import BBox
from visiofirm.errors import InferenceFailed
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.hub import DEFAULT_SAM2, pretrained, sam2_checkpoint
from visiofirm.inference.registry import Segmenter

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Sam2Encoding:
    """One image, encoded once for any number of prompts."""

    embeddings: list[torch.Tensor]
    original_sizes: torch.Tensor
    width: int
    height: int


class Sam2Segmenter(Segmenter):
    """SAM 2.1 prompted by boxes, clicks, or both."""

    name = "sam2"

    def __init__(self, *, weights: str = DEFAULT_SAM2, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        self.weights = sam2_checkpoint(weights)
        try:
            self._processor: Sam2Processor = pretrained(Sam2Processor, self.weights)
            model: Sam2Model = pretrained(Sam2Model, self.weights)
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed(f"Could not load SAM 2 weights {self.weights!r}", cause=str(exc)) from exc
        self._model: Sam2Model | None = model.to(self.policy.torch_device).eval()
        logger.info("SAM 2 ready on %s", self.policy.describe())

    def _loaded(self) -> Sam2Model:
        if self._model is None:
            raise InferenceFailed("SAM 2 was closed")
        return self._model

    def encode(self, image: Image.Image) -> Sam2Encoding:
        rgb = image.convert("RGB")
        inputs = self._processor(images=rgb, return_tensors="pt")
        try:
            with self.policy.inference():
                embeddings = self._loaded().get_image_embeddings(
                    inputs["pixel_values"].to(self.policy.torch_device)
                )
        except Exception as exc:  # noqa: BLE001
            raise InferenceFailed("SAM 2 could not encode the image", cause=str(exc)) from exc
        return Sam2Encoding(embeddings, inputs["original_sizes"], rgb.width, rgb.height)

    def _masks(
        self,
        encoded: Sam2Encoding,
        *,
        points: list[list[list[list[float]]]] | None = None,
        labels: list[list[list[int]]] | None = None,
        boxes: list[list[list[float]]] | None = None,
        multimask: bool,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """``(masks, scores)`` per object: ``(objects, candidates, H, W)`` and ``(objects, candidates)``."""
        prompt = self._processor(
            input_points=points,
            input_labels=labels,
            input_boxes=boxes,
            original_sizes=encoded.original_sizes,
            return_tensors="pt",
        )
        device = self.policy.torch_device
        try:
            with self.policy.inference():
                out = self._loaded()(
                    image_embeddings=encoded.embeddings,
                    input_points=prompt["input_points"].to(device) if points else None,
                    input_labels=prompt["input_labels"].to(device) if points else None,
                    input_boxes=prompt["input_boxes"].to(device) if boxes else None,
                    multimask_output=multimask,
                )
        except Exception as exc:  # noqa: BLE001
            raise InferenceFailed("SAM 2 inference failed", cause=str(exc)) from exc
        masks = self._processor.post_process_masks(out.pred_masks.float().cpu(), encoded.original_sizes)[0]
        return masks, out.iou_scores[0].float().cpu()

    def segment(self, image: Image.Image, boxes: Sequence[BBox]) -> np.ndarray:
        if not boxes:
            return self._empty(image)
        masks, _ = self._masks(
            self.encode(image), boxes=[[[float(v) for v in box.xyxy] for box in boxes]], multimask=False
        )
        return masks[:, 0].numpy().astype(np.float32)

    def prompt(
        self,
        encoded: object,
        points: Sequence[tuple[float, float]] = (),
        labels: Sequence[int] = (),
        box: tuple[float, float, float, float] | None = None,
        *,
        multimask: bool = True,
    ) -> tuple[np.ndarray, np.ndarray]:
        if not isinstance(encoded, Sam2Encoding):
            raise InferenceFailed("SAM 2 was given an encoding it did not make")
        if not points and box is None:
            empty = np.zeros((0, encoded.height, encoded.width), dtype=bool)
            return empty, np.zeros(0, dtype=np.float32)
        masks, scores = self._masks(
            encoded,
            points=[[[[float(x), float(y)] for x, y in points]]] if points else None,
            labels=[[[int(label) for label in labels]]] if points else None,
            boxes=[[[float(v) for v in box]]] if box is not None else None,
            multimask=multimask,
        )
        return masks[0].numpy().astype(bool), scores[0].numpy().astype(np.float32)

    def close(self) -> None:
        self._model = None
        self.policy.release()
