"""Semantic segmentation models: a class for every pixel.

Two families, both answering with a class map the size of the image:

* Hugging Face's semantic-segmentation models through ``transformers``
  (EoMT, UperNet with a ConvNeXt backbone, SegFormer), trained on COCO's or
  ADE20K's scene classes. They give a probability per pixel, so a class's
  confidence is the mean probability of the pixels it won.
* Ultralytics' YOLO26 ``-sem`` weights, with the ultralytics extra. They give
  only the class map; their classes carry a confidence of 1.

No torch before a model is loaded.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np
from PIL import Image

from visiofirm.core.arrays import Integers
from visiofirm.inference.failures import loading
from visiofirm.inference.registry import SEMANTIC_MODELS
from visiofirm.inference.weights import get_or_download_model, require_ultralytics


@dataclass(frozen=True, slots=True)
class ClassMap:
    """A model's answer: class ids per pixel, their names, and how sure it was of each."""

    classes: Integers  # (H, W)
    names: Mapping[int, str]
    scores: Mapping[int, float]


class SemanticModel(Protocol):
    def predict(self, image: Image.Image) -> ClassMap:
        """The class of each pixel of an RGB picture."""

    def close(self) -> None: ...


class YoloSemantic:
    """A YOLO26 ``-sem`` weight, or any Ultralytics semantic-segmentation model."""

    def __init__(self, weights: str, *, device: str = "auto") -> None:
        from visiofirm.inference.yolo import Yolo

        self._yolo = Yolo(weights, device=device)
        self._yolo.require({"semantic"}, "it gives no class to each pixel")

    def predict(self, image: Image.Image) -> ClassMap:
        classes = self._yolo.dense(image).astype(np.int32)
        return ClassMap(classes, self._yolo.names, {int(c): 1.0 for c in np.unique(classes)})

    def close(self) -> None:
        self._yolo.close()


def is_semantic(model: str) -> bool:
    """Whether ``model`` is one of these: a Hub model's short name, or a YOLO weight made for the task."""
    if not model.endswith(".pt"):
        return model in SEMANTIC_MODELS
    require_ultralytics()
    path = get_or_download_model(model)
    now = Path(path).stat()
    return _task_of(path, now.st_mtime_ns, now.st_size) == "semantic"


@lru_cache(maxsize=32)
def _task_of(path: str, _changed: int, _size: int) -> str:
    """The weight has to be loaded to know: once, until its file is another."""
    with loading(Path(path).name):
        from visiofirm.inference.yolo import Yolo

        yolo = Yolo(path, device="cpu")
        yolo.close()
        return yolo.task


def load_semantic(model: str, *, device: str = "auto") -> SemanticModel:
    with loading(Path(model).name):
        if model.startswith("eomt-") and model in SEMANTIC_MODELS:
            from visiofirm.inference.eomt import EomtScene

            return EomtScene(SEMANTIC_MODELS[model], device=device)
        if model in SEMANTIC_MODELS:
            from visiofirm.inference.scene_models import SceneModel

            return SceneModel(SEMANTIC_MODELS[model], device=device)
        return YoloSemantic(model, device=device)
