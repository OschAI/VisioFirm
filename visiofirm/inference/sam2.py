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
from typing import Protocol

import numpy as np
import torch
from PIL import Image
from transformers import Sam2Model, Sam2Processor
from transformers.models.sam2.modeling_sam2 import Sam2SinePositionEmbedding

from visiofirm.core.arrays import Floats, Truths
from visiofirm.domain import BBox
from visiofirm.errors import InferenceFailed
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.failures import running
from visiofirm.inference.hub import DEFAULT_SAM2, pretrained

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Sam2Encoding:
    """One image, encoded once for any number of prompts."""

    embeddings: list[torch.Tensor]
    original_sizes: torch.Tensor


class Upscales(Protocol):
    """What SAM 2's processors of pictures and of videos bring masks to the picture's size with."""

    def post_process_masks(
        self, _masks: torch.Tensor | list[torch.Tensor], /, original_sizes: torch.Tensor
    ) -> list[torch.Tensor]: ...


def drop_grid() -> None:
    """The library keeps the last position grid it built, on the graphics card: a tiny one takes its place."""
    Sam2SinePositionEmbedding.build_sine_position_embedding(torch.Size([1, 1, 1, 1]), "cpu", torch.float32, 2)


class Sam2Segmenter:
    """SAM 2.1 prompted by boxes, clicks, or both."""

    name = "sam2"

    def __init__(self, *, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        self._processor = pretrained(Sam2Processor, DEFAULT_SAM2)
        self._model = pretrained(Sam2Model, DEFAULT_SAM2)
        self._model.to(self.policy.torch_device).eval()
        logger.info("SAM 2 ready on %s", self.policy.describe())

    def encode(self, image: Image.Image) -> Sam2Encoding:
        with running("SAM 2"):
            inputs = self._processor(images=image, return_tensors="pt")
            with self.policy.inference():
                embeddings = self._model.get_image_embeddings(
                    inputs["pixel_values"].to(self.policy.torch_device)
                )
            return Sam2Encoding(embeddings, inputs["original_sizes"])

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
        device = self.policy.torch_device
        with running("SAM 2"):
            prompt = self._processor(
                input_points=points,
                input_labels=labels,
                input_boxes=boxes,
                original_sizes=encoded.original_sizes,
                return_tensors="pt",
            )
            with self.policy.inference():
                out = self._model(
                    image_embeddings=encoded.embeddings,
                    input_points=prompt["input_points"].to(device) if points else None,
                    input_labels=prompt["input_labels"].to(device) if points else None,
                    input_boxes=prompt["input_boxes"].to(device) if boxes else None,
                    multimask_output=multimask,
                )
            processor: Upscales = self._processor
            [masks] = processor.post_process_masks(out.pred_masks.float().cpu(), encoded.original_sizes)
            return masks, out.iou_scores[0].float().cpu()

    def segment(self, image: Image.Image, boxes: Sequence[BBox]) -> Truths:
        if not boxes:
            return np.zeros((0, image.height, image.width), dtype=bool)
        masks, _ = self._masks(
            self.encode(image), boxes=[[[float(v) for v in box.xyxy] for box in boxes]], multimask=False
        )
        return masks[:, 0].numpy().astype(bool)

    def prompt(
        self,
        encoded: object,
        points: Sequence[tuple[float, float]],
        labels: Sequence[int],
        box: tuple[float, float, float, float] | None,
        *,
        multimask: bool = True,
    ) -> tuple[Truths, Floats]:
        if not isinstance(encoded, Sam2Encoding):
            raise InferenceFailed("SAM 2 was given an encoding it did not make")
        masks, scores = self._masks(
            encoded,
            points=[[[[float(x), float(y)] for x, y in points]]] if points else None,
            labels=[[[int(label) for label in labels]]] if points else None,
            boxes=[[[float(v) for v in box]]] if box is not None else None,
            multimask=multimask,
        )
        return masks[0].numpy().astype(bool), scores[0].numpy().astype(np.float32)

    def close(self) -> None:
        del self._model, self._processor
        drop_grid()
