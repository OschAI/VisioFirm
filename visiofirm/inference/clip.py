"""CLIP through ``transformers``: zero-shot labels for a picture, and pictures and texts as vectors to compare.

CLIP's similarity is defined on L2-normalised embeddings scaled by a learned
temperature.  ``logits_per_image`` applies both, so the confidences are
calibrated.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import numpy as np
import torch
from numpy.typing import NDArray
from PIL import Image
from transformers import CLIPModel, CLIPProcessor
from transformers.modeling_outputs import BaseModelOutputWithPooling

from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.failures import running
from visiofirm.inference.hub import pretrained

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "openai/clip-vit-base-patch32"


class ClipLabeler:
    """Scores a picture against candidate labels."""

    def __init__(self, *, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        self._model = pretrained(CLIPModel, DEFAULT_MODEL)
        self._model.to(self.policy.torch_device).eval()
        self._processor = pretrained(CLIPProcessor, DEFAULT_MODEL)
        logger.info("CLIP ready on %s", self.policy.describe())

    def best(self, image: Image.Image, labels: Sequence[str]) -> tuple[str, float]:
        """The likeliest label and how likely it is among them."""
        with running("CLIP"):
            prompts = [f"a photo of a {label}" for label in labels]
            inputs = self._processor(text=prompts, images=image, return_tensors="pt", padding=True)
            with self.policy.inference():
                logits = self._model(**inputs.to(self.policy.torch_device)).logits_per_image
            likely: list[float] = logits.softmax(dim=-1)[0].tolist()
        score, at = max((score, -at) for at, score in enumerate(likely))
        return labels[-at], score

    def close(self) -> None:
        del self._model, self._processor


class ClipEmbedder:
    """Turns pictures and texts into vectors of length one: how alike two are is their dot product."""

    def __init__(self, model_id: str = DEFAULT_MODEL, *, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        self._model = pretrained(CLIPModel, model_id)
        self._model.to(self.policy.torch_device).eval()
        self._processor = pretrained(CLIPProcessor, model_id)

    def images(self, pictures: Sequence[Image.Image]) -> NDArray[np.float32]:
        """One row for each picture."""
        inputs = self._processor(images=list(pictures), return_tensors="pt").to(self.policy.torch_device)
        with self.policy.inference():
            return _unit(self._model.get_image_features(**inputs))

    def text(self, query: str) -> NDArray[np.float32]:
        inputs = self._processor(text=[query], return_tensors="pt", padding=True)
        with self.policy.inference():
            rows = _unit(self._model.get_text_features(**inputs.to(self.policy.torch_device)))
        first: NDArray[np.float32] = rows[0]
        return first


def _unit(output: torch.Tensor | BaseModelOutputWithPooling) -> NDArray[np.float32]:
    """The rows scaled to length one; ``transformers`` gives them as they are, or since 5.0 within an output."""
    features = output if isinstance(output, torch.Tensor) else output.pooler_output
    assert features is not None
    rows: NDArray[np.float32] = (features / features.norm(dim=-1, keepdim=True)).float().cpu().numpy()
    return rows
