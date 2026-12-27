"""Inference backend registry.

Deliberately free of torch.  The platform process must be able to answer "what
models could run here?" -- and serve the whole annotation UI -- without
importing an ML stack of a gigabyte that it will never call: torch comes with the loaders
in :mod:`visiofirm.inference.detection`, :mod:`~visiofirm.inference.segmentation`
and their like.

That split is what lets ``pip install visiofirm`` stay a ~300 MB platform (~500 MB on Linux) and
``pip install visiofirm[inference]`` add the models.
"""

from __future__ import annotations

import importlib.util
import shutil
from dataclasses import dataclass

from visiofirm.errors import ValidationFailed


@dataclass(frozen=True, slots=True)
class BackendSpec:
    """A model backend, described without importing it."""

    name: str
    requires: tuple[str, ...]
    description: str
    install: str  # the command that installs them

    @property
    def missing(self) -> list[str]:
        return [module for module in self.requires if importlib.util.find_spec(module) is None]

    @property
    def is_available(self) -> bool:
        return not self.missing


INFERENCE_HINT = "pip install 'visiofirm[inference]'"

SEGMENTERS: tuple[BackendSpec, ...] = (
    BackendSpec(
        name="sam2",
        requires=("torch", "transformers"),
        description="SAM 2.1 tiny (default)",
        install=INFERENCE_HINT,
    ),
    BackendSpec(
        name="efficientsam3",
        requires=("torch", "sam3", "einops"),
        description="EfficientSAM3 distilled SAM3 (install from git)",
        install='pip install "git+https://github.com/SimonZeng7108/efficientsam3.git" einops',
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
# EoMT small learned COCO's things and scenes; the others ADE20K's 150 indoor and
# outdoor scene classes. EoMT and UperNet are MIT, SegFormer is under NVIDIA's
# non-commercial licence. On 300 COCO photographs the mIoU was 64 for EoMT small,
# 58 for EoMT large and 42 for UperNet.
SEMANTIC_MODELS = {
    "eomt-small-coco": "tue-mps/coco_panoptic_eomt_small_640_2x",
    "eomt-large-ade": "tue-mps/ade20k_semantic_eomt_large_512",
    "upernet-convnext-tiny": "openmmlab/upernet-convnext-tiny",
    "segformer-b0-ade": "nvidia/segformer-b0-finetuned-ade-512-512",
}

ULTRALYTICS_HINT = "pip install 'visiofirm[ultralytics]'"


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
    extra: str | None = None  # the one that installs it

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
        return f"pip install 'visiofirm[{self.extra}]'" if self.missing else None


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
        extra="ocr",
    ),
    OcrSpec(
        name="doctr",
        label="docTR",
        licence="Apache-2.0 (code)",
        runtime="PyTorch",
        description="DBNet and a recognition head; strong on documents. Installed with [doctr].",
        requires=("doctr", "torch"),
        extra="doctr",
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


def resolve_ocr(name: str = "auto") -> str:
    """The OCR engine ``name`` stands for: ``auto`` is the first available in preference order."""
    if name != "auto":
        if name not in _OCR_BY_NAME:
            raise ValidationFailed(f"Unknown OCR engine {name!r}", known=sorted(_OCR_BY_NAME))
        return name
    for candidate in OCR_PREFERENCE:
        if _OCR_BY_NAME[candidate].is_available:
            return candidate
    return OCR_PREFERENCE[0]


def ultralytics_installed() -> bool:
    """Whether the optional, AGPL-licensed Ultralytics models can run here."""
    return importlib.util.find_spec("ultralytics") is not None


def resolve(name: str = "auto") -> str:
    """The backend ``name`` stands for: ``auto`` is the best one installed, or to install."""
    if name != "auto":
        return name
    for candidate in PREFERENCE:
        if _BY_NAME[candidate].is_available:
            return candidate
    return PREFERENCE[0]
