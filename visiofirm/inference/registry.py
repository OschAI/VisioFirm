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
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np

from visiofirm.errors import InferenceFailed


class Segmenter(ABC):
    """Turns box prompts into binary instance masks."""

    name: ClassVar[str] = "segmenter"

    @abstractmethod
    def segment(self, image: Any, boxes: Sequence[Any]) -> np.ndarray:
        """Return an ``(N, H, W)`` float32 array holding one mask per box."""

    @staticmethod
    def _empty(image: Any) -> np.ndarray:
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

    def load(self, **kwargs: Any) -> Any:
        if not self.is_available:
            raise InferenceFailed(
                f"Backend {self.name!r} is unavailable; install its dependencies",
                missing=self.missing,
                hint="pip install 'visiofirm[inference]'" if "torch" in self.missing else None,
            )
        module_path, _, attribute = self.target.partition(":")
        try:
            return getattr(importlib.import_module(module_path), attribute)(**kwargs)
        except InferenceFailed:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed(
                f"Could not initialise backend {self.name!r}", cause=str(exc)
            ) from exc


SEGMENTERS: tuple[BackendSpec, ...] = (
    BackendSpec(
        name="sam2",
        target="visiofirm.inference.segmentation:UltralyticsSAMSegmenter",
        requires=("torch", "ultralytics"),
        description="SAM 2.1 through Ultralytics (default)",
    ),
    BackendSpec(
        name="efficientsam3",
        target="visiofirm.inference.efficientsam3:EfficientSAM3Segmenter",
        requires=("torch", "sam3"),
        description="EfficientSAM3 distilled SAM3 (optional; install from git)",
    ),
)

_BY_NAME = {spec.name: spec for spec in SEGMENTERS}


def describe() -> list[BackendSpec]:
    """Every known backend, available or not."""
    return list(SEGMENTERS)


def available() -> list[str]:
    """Names of backends whose dependencies are installed."""
    return sorted(spec.name for spec in SEGMENTERS if spec.is_available)


def load(name: str = "sam2", **kwargs: Any) -> Segmenter:
    """Instantiate a backend by name."""
    spec = _BY_NAME.get(name)
    if spec is None:
        raise InferenceFailed(f"Unknown segmentation backend {name!r}", known=sorted(_BY_NAME))
    return spec.load(**kwargs)
