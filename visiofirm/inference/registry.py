"""Inference backend registry.

Deliberately free of torch.  The platform process must be able to answer "what
models could run here?" -- and serve the whole annotation UI -- without
importing a 718 MB ML stack it will never call.  Backends are therefore
declared by import path and only resolved when one is actually loaded, so
``describe()`` costs nothing and ``load()`` is where torch appears.

That split is what lets ``pip install visiofirm`` stay a ~120 MB platform and
``pip install visiofirm[inference]`` add the models.
"""

from __future__ import annotations

import importlib
import importlib.util
import shutil
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import ClassVar

import numpy as np
from PIL import Image

from visiofirm.domain import BBox
from visiofirm.errors import InferenceFailed


class Segmenter(ABC):
    """Turns box prompts into binary instance masks."""

    name: ClassVar[str] = "segmenter"

    @abstractmethod
    def segment(self, image: Image.Image, boxes: Sequence[BBox]) -> np.ndarray:
        """Return an ``(N, H, W)`` float32 array holding one mask per box."""

    def encode(self, image: Image.Image) -> object:
        """Prepare an image for :meth:`prompt`. What it returns is the backend's
        own business; a backend that can caches its image encoding in it."""
        raise InferenceFailed(f"Backend {self.name!r} does not answer clicks")

    def prompt(
        self,
        encoded: object,
        points: Sequence[tuple[float, float]] = (),
        labels: Sequence[int] = (),
        box: tuple[float, float, float, float] | None = None,
        *,
        multimask: bool = True,
    ) -> tuple[np.ndarray, np.ndarray]:
        """``(masks, scores)`` for clicks and/or a box on what :meth:`encode` returned."""
        raise InferenceFailed(f"Backend {self.name!r} does not answer clicks")

    @staticmethod
    def _empty(image: Image.Image) -> np.ndarray:
        width, height = image.size
        return np.zeros((0, height, width), dtype=np.float32)

    def close(self) -> None:
        """Release model memory. Idempotent.

        Not abstract: most backends hold nothing that needs releasing, and
        making every one of them write an empty override would be noise.
        """

    def __enter__(self) -> Segmenter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


@dataclass(frozen=True, slots=True)
class BackendSpec:
    """A model backend, described without importing it."""

    name: str
    target: str
    requires: tuple[str, ...]
    description: str

    @property
    def missing(self) -> list[str]:
        return [module for module in self.requires if importlib.util.find_spec(module) is None]

    @property
    def is_available(self) -> bool:
        return not self.missing

    def load(self, *, device: str, weights: str | None) -> Segmenter:
        if not self.is_available:
            raise InferenceFailed(
                f"Backend {self.name!r} is unavailable; install its dependencies",
                missing=self.missing,
                hint="pip install 'visiofirm[inference]'" if "torch" in self.missing else None,
            )
        module_path, _, attribute = self.target.partition(":")
        try:
            factory: Callable[..., Segmenter] = getattr(importlib.import_module(module_path), attribute)
            return factory(device=device) if weights is None else factory(device=device, weights=weights)
        except InferenceFailed:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed(f"Could not initialise backend {self.name!r}", cause=str(exc)) from exc


SEGMENTERS: tuple[BackendSpec, ...] = (
    BackendSpec(
        name="sam2",
        target="visiofirm.inference.segmentation:Sam2Segmenter",
        requires=("torch", "transformers"),
        description="SAM 2.1 tiny (default)",
    ),
    BackendSpec(
        name="efficientsam3",
        target="visiofirm.inference.efficientsam3:EfficientSAM3Segmenter",
        requires=("torch", "sam3", "einops"),
        description="EfficientSAM3 distilled SAM3 (install from git)",
    ),
)

# The preference order behind "auto". Measured on 80 COCO objects, SAM 2.1
# tiny gave a mask overlapping the truth by more than 0.7 for 57% of single
# clicks and 86% of boxes; EfficientSAM3's point-and-box checkpoint, 39% and
# 66%. SAM 2.1 also loads in 0.5 s rather than 7 s, in a fifth of the memory.
PREFERENCE = ("sam2", "efficientsam3")

_BY_NAME = {spec.name: spec for spec in SEGMENTERS}

# Closed-set detectors that need no extra: RT-DETRv2 (Apache-2.0), trained on
# COCO's 80 classes, through ``transformers``.
DETECTORS = {
    "rtdetr-v2-r18": "PekingU/rtdetr_v2_r18vd",
    "rtdetr-v2-r34": "PekingU/rtdetr_v2_r34vd",
    "rtdetr-v2-r50": "PekingU/rtdetr_v2_r50vd",
    "rtdetr-v2-r101": "PekingU/rtdetr_v2_r101vd",
}

# Semantic segmentation through ``transformers``, by the name the API takes.
# Both learned ADE20K's 150 indoor and outdoor scene classes. UperNet is MIT;
# SegFormer is far smaller and faster, under NVIDIA's non-commercial licence.
SEMANTIC_MODELS = {
    "upernet-convnext-tiny": "openmmlab/upernet-convnext-tiny",
    "segformer-b0-ade": "nvidia/segformer-b0-finetuned-ade-512-512",
}

ULTRALYTICS_HINT = "pip install 'visiofirm[ultralytics]'"
OCR_HINT = "pip install 'visiofirm[ocr]'"


@dataclass(frozen=True, slots=True)
class OcrSpec:
    """One local OCR engine, described without importing it."""

    name: str
    label: str
    licence: str
    runtime: str
    description: str
    requires: tuple[str, ...] = ()
    binary: str | None = None
    default: bool = False

    @property
    def missing(self) -> list[str]:
        missing = [module for module in self.requires if importlib.util.find_spec(module) is None]
        if self.binary and shutil.which(self.binary) is None:
            missing.append(self.binary)
        return missing

    @property
    def is_available(self) -> bool:
        return not self.missing

    def hint(self) -> str | None:
        if self.binary in self.missing:
            return f"install {self.binary} (e.g. apt install tesseract-ocr)"
        return OCR_HINT if any(m in self.requires for m in self.missing) else None


# Local, permissively licensed engines only. RapidOCR (PP-OCRv5 ONNX, Apache-2.0
# code and models) is the default; docTR runs on torch; Tesseract is used when
# its binary is on PATH. EasyOCR is not shipped (CRAFT weights have no stated
# licence) and Surya is excluded (OpenRAIL-M weights with commercial limits).
OCR_ENGINES: tuple[OcrSpec, ...] = (
    OcrSpec(
        name="rapidocr",
        label="RapidOCR (PP-OCRv5)",
        licence="Apache-2.0 (code and models)",
        runtime="onnxruntime, CPU",
        description="PP-OCRv5 detection, direction and recognition. Fast on CPU; models download on first use.",
        requires=("rapidocr", "onnxruntime"),
        default=True,
    ),
    OcrSpec(
        name="doctr",
        label="docTR",
        licence="Apache-2.0 (code)",
        runtime="PyTorch",
        description="DBNet and a recognition head; strong on documents. Installed with [inference].",
        requires=("doctr", "torch"),
    ),
    OcrSpec(
        name="tesseract",
        label="Tesseract",
        licence="Apache-2.0",
        runtime="system binary",
        description="100+ languages; used when a tesseract binary is on PATH.",
        binary="tesseract",
    ),
)

OCR_PREFERENCE = ("rapidocr", "doctr", "tesseract")
_OCR_BY_NAME = {spec.name: spec for spec in OCR_ENGINES}


def ocr_engines() -> tuple[OcrSpec, ...]:
    return OCR_ENGINES


def resolve_ocr(name: str = "auto") -> str:
    """The OCR engine ``name`` stands for: ``auto`` is the first available in preference order."""
    if name != "auto":
        if name not in _OCR_BY_NAME:
            raise InferenceFailed(f"Unknown OCR engine {name!r}", known=sorted(_OCR_BY_NAME))
        return name
    for candidate in OCR_PREFERENCE:
        if _OCR_BY_NAME[candidate].is_available:
            return candidate
    return OCR_PREFERENCE[0]


def ultralytics_installed() -> bool:
    """Whether the optional, AGPL-licensed Ultralytics models can run here."""
    return importlib.util.find_spec("ultralytics") is not None


def describe() -> list[BackendSpec]:
    """Every known backend, available or not."""
    return list(SEGMENTERS)


def available() -> list[str]:
    """Names of backends whose dependencies are installed."""
    return sorted(spec.name for spec in SEGMENTERS if spec.is_available)


def resolve(name: str = "auto") -> str:
    """The backend ``name`` stands for: ``auto`` is the best one installed."""
    if name != "auto":
        return name
    for candidate in PREFERENCE:
        if _BY_NAME[candidate].is_available:
            return candidate
    return PREFERENCE[-1]


def load(name: str = "auto", *, device: str = "auto", weights: str | None = None) -> Segmenter:
    """Instantiate a backend by name, or the best installed one for ``auto``."""
    name = resolve(name)
    spec = _BY_NAME.get(name)
    if spec is None:
        raise InferenceFailed(f"Unknown segmentation backend {name!r}", known=sorted(_BY_NAME))
    return spec.load(device=device, weights=weights)
