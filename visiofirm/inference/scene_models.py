"""The Hub's semantic-segmentation models, through ``transformers``."""

from __future__ import annotations

import logging
from collections.abc import Mapping

import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModelForSemanticSegmentation

from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.failures import running
from visiofirm.inference.hub import pretrained
from visiofirm.inference.semantic import ClassMap

logger = logging.getLogger(__name__)

# Logits are upsampled to at most this side before the arg-max, then the class
# map is resized to the image: 150 classes at full size would be gigabytes.
MAX_SIDE = 1024


class SceneModel:
    def __init__(self, model_id: str, *, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        self._name = model_id
        self._processor = pretrained(AutoImageProcessor, model_id)
        self._model = pretrained(AutoModelForSemanticSegmentation, model_id)
        self._model.to(self.policy.torch_device).eval()
        self._names = {int(k): str(v) for k, v in self._model.config.id2label.items()}
        logger.info("Semantic model %s ready on %s", model_id, self.policy.describe())

    def predict(self, image: Image.Image) -> ClassMap:
        with running(self._name):
            inputs = self._processor(images=image, return_tensors="pt").to(self.policy.torch_device)
            with self.policy.inference():
                logits = self._model(**inputs).logits
            probabilities = torch.nn.functional.interpolate(
                logits.float(), size=working_size(image), mode="bilinear", align_corners=False
            )[0].softmax(dim=0)
            return class_map(probabilities, image, self._names)

    def close(self) -> None:
        del self._model, self._processor


def working_size(image: Image.Image) -> tuple[int, int]:
    """Height and width of the picture, its longest side at most ``MAX_SIDE``."""
    scale = min(1.0, MAX_SIDE / max(image.size))
    return max(1, round(image.height * scale)), max(1, round(image.width * scale))


def class_map(probabilities: torch.Tensor, image: Image.Image, names: Mapping[int, str]) -> ClassMap:
    """The likeliest class of each pixel, as large as the picture; a class is as sure as its pixels on average."""
    best, classes = probabilities.max(dim=0)
    ids = classes.cpu().numpy().astype(np.int32)
    sure = best.cpu().numpy()
    counts = np.bincount(ids.ravel())
    sums = np.bincount(ids.ravel(), weights=sure.ravel())
    scores = {int(c): float(sums[c] / counts[c]) for c in np.flatnonzero(counts)}
    full = np.asarray(Image.fromarray(ids).resize(image.size, Image.Resampling.NEAREST))
    return ClassMap(full, names, scores)
