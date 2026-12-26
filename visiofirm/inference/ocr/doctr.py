"""docTR on PyTorch: strong on documents, whose words come in lines and blocks."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from PIL import Image

from visiofirm.config import get_settings
from visiofirm.inference.failures import running
from visiofirm.inference.ocr.reading import Bounds, TextBox, Word, grouped


class DocTrEngine:
    name = "doctr"

    def __init__(self) -> None:
        # docTR reads this as it is imported.
        os.environ.setdefault("DOCTR_CACHE_DIR", str(Path(get_settings().cache_dir) / "models" / "doctr"))
        from doctr.models import ocr_predictor

        self._model = ocr_predictor(pretrained=True)

    def read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        with running("docTR"):
            document = self._model([np.asarray(image)])
            words = [
                Word(
                    str(word.value),
                    float(word.confidence),
                    _pixels(word.geometry, image),
                    id(line),
                    id(block),
                )
                for page in document.pages
                for block in page.blocks
                for line in block.lines
                for word in line.words
            ]
        return grouped(words, granularity)

    def close(self) -> None:
        del self._model


def _pixels(corners: tuple[tuple[float, float], tuple[float, float]], image: Image.Image) -> Bounds:
    """docTR places a word in parts of the page."""
    (x1, y1), (x2, y2) = corners
    return (
        x1 * image.width,
        y1 * image.height,
        max(1e-3, (x2 - x1) * image.width),
        max(1e-3, (y2 - y1) * image.height),
    )
