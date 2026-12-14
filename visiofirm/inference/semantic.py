"""Semantic segmentation models: a class for every pixel.

Two families, both answering with a class map the size of the image:

* Hugging Face's semantic-segmentation models through ``transformers``
  (UperNet with a ConvNeXt backbone, SegFormer), trained on ADE20K's 150
  scene classes. They give a probability per pixel, so a class's confidence
  is the mean probability of the pixels it won.
* Ultralytics' YOLO26 ``-sem`` weights, with the ultralytics extra. They give
  only the class map; their classes carry a confidence of 1.

Imports torch: loaded only when a semantic model is asked for.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import numpy as np
import torch
from PIL import Image

from visiofirm.errors import InferenceFailed
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.hub import pretrained
from visiofirm.inference.registry import SEMANTIC_MODELS, ULTRALYTICS_HINT, ultralytics_installed

if TYPE_CHECKING:  # the ultralytics extra
    from ultralytics import YOLO

logger = logging.getLogger(__name__)

# Logits are upsampled to at most this side before the arg-max, then the class
# map is resized to the image: 150 classes at full size would be gigabytes.
MAX_SIDE = 1024


@dataclass(frozen=True, slots=True)
class ClassMap:
    """A model's answer: class ids per pixel, their names, and how sure it was of each."""

    classes: np.ndarray  # (H, W) integer class ids
    names: dict[int, str]
    scores: dict[int, float]


class SemanticModel(Protocol):
    policy: DevicePolicy

    def predict(self, image: Image.Image) -> ClassMap: ...


class TransformersSemantic:
    """A ``transformers`` semantic-segmentation model from the Hub."""

    def __init__(self, model_id: str, *, device: str = "auto") -> None:
        from transformers import AutoImageProcessor, AutoModelForSemanticSegmentation

        self.policy = DevicePolicy.resolve(device)
        try:
            self._processor = pretrained(AutoImageProcessor, model_id)
            self._model = (
                pretrained(AutoModelForSemanticSegmentation, model_id).to(self.policy.torch_device).eval()
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed(
                "Could not load the semantic model", model=model_id, cause=str(exc)
            ) from exc
        self._names = {int(k): str(v) for k, v in self._model.config.id2label.items()}
        logger.info("Semantic model %s ready on %s", model_id, self.policy.describe())

    def predict(self, image: Image.Image) -> ClassMap:
        width, height = image.size
        scale = min(1.0, MAX_SIDE / max(width, height))
        size = (max(1, round(height * scale)), max(1, round(width * scale)))
        inputs = self._processor(images=image.convert("RGB"), return_tensors="pt").to(
            self.policy.torch_device
        )
        with self.policy.inference():
            logits = self._model(**inputs).logits
        probabilities = torch.nn.functional.interpolate(
            logits.float(), size=size, mode="bilinear", align_corners=False
        )[0].softmax(dim=0)
        best, classes = probabilities.max(dim=0)
        ids = classes.cpu().numpy().astype(np.int32)
        sure = best.cpu().numpy()
        counts = np.bincount(ids.ravel())
        sums = np.bincount(ids.ravel(), weights=sure.ravel())
        scores = {int(c): float(sums[c] / counts[c]) for c in np.flatnonzero(counts)}
        full = np.asarray(Image.fromarray(ids).resize((width, height), Image.NEAREST))
        return ClassMap(full, self._names, scores)


class UltralyticsSemantic:
    """A YOLO26 ``-sem`` weight, or any Ultralytics semantic-segmentation model."""

    def __init__(self, model: YOLO, *, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        self._model = model

    def predict(self, image: Image.Image) -> ClassMap:
        result = self._model.predict(image.convert("RGB"), device=self.policy.device, verbose=False)[0]
        classes = result.semantic_mask.data.cpu().numpy().astype(np.int32)
        names = {int(k): str(v) for k, v in result.names.items()}
        return ClassMap(classes, names, {int(c): 1.0 for c in np.unique(classes)})


def load(model: str, *, device: str = "auto") -> SemanticModel | None:
    """The semantic model ``model`` names, or None when it names another kind.

    A Hub model by its short name (see ``SEMANTIC_MODELS``), or an Ultralytics
    weight -- published or a local ``.pt`` -- whose task is semantic.
    """
    if model in SEMANTIC_MODELS:
        return TransformersSemantic(SEMANTIC_MODELS[model], device=device)
    if not model.endswith(".pt"):
        return None
    if not ultralytics_installed():
        raise InferenceFailed("YOLO models need the Ultralytics extra", model=model, hint=ULTRALYTICS_HINT)
    from ultralytics import YOLO

    from visiofirm.utils.downloader import get_or_download_model

    weights = YOLO(get_or_download_model(model))
    return UltralyticsSemantic(weights, device=device) if weights.task == "semantic" else None
