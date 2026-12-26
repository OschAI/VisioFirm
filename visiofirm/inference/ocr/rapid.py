"""PP-OCRv5 ONNX through RapidOCR: Apache-2.0 code and models, fast on CPU."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol, cast

import numpy as np
from PIL import Image

from visiofirm.config import get_settings
from visiofirm.core.arrays import Bytes, Doubles
from visiofirm.inference.failures import loading, running
from visiofirm.inference.ocr.reading import TextBox, split_words, text_box

# BCP-47 primary subtags to the PP-OCRv5 recognition models RapidOCR ships.
_LANGUAGES = {
    "zh": "ch",
    "ch": "ch",
    "ja": "ch",
    "ko": "korean",
    "ar": "arabic",
    "th": "th",
    "el": "el",
    "hi": "devanagari",
    "mr": "devanagari",
    "ne": "devanagari",
    "ta": "ta",
    "te": "te",
    "ru": "eslav",
    "uk": "eslav",
    "be": "eslav",
    "bg": "cyrillic",
    "mk": "cyrillic",
    "sr": "cyrillic",
    "en": "en",
}


class _Read(Protocol):
    boxes: Doubles | None
    txts: Sequence[str] | None
    scores: Sequence[float] | None


# RapidOCR's answer depends on its arguments; for a picture alone it is this one.
_Engine = Callable[[Bytes], _Read]


def rapidocr_language(codes: Sequence[str]) -> str:
    """The RapidOCR recognition language for a BCP-47 code; Latin scripts share one model."""
    if not codes:
        return "en"
    base = codes[0].split("-")[0].lower()
    return _LANGUAGES.get(base, "latin")


class RapidOcrEngine:
    name = "rapidocr"

    def __init__(self) -> None:
        self._engines: dict[str, _Engine] = {}
        self._turn = threading.Lock()

    def _load(self, language: str) -> _Engine:
        if language not in self._engines:
            with loading("RapidOCR's PP-OCRv5 models"):
                self._engines[language] = _engine(language)
        return self._engines[language]

    def read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        with self._turn:
            engine = self._load(rapidocr_language(languages))
            with running("RapidOCR"):
                result = engine(np.asarray(image))
                if result.boxes is None or result.txts is None:  # nothing read
                    return []
                corners = np.asarray(result.boxes, dtype=np.float64).tolist()
                texts, scores = list(result.txts), list(result.scores or [0.0] * len(result.txts))
        found = [
            text_box(text, float(score), [(x, y) for x, y in points])
            for points, text, score in zip(corners, texts, scores, strict=True)
        ]
        lines = [line for line in found if line is not None]
        return [word for line in lines for word in split_words(line)] if granularity == "word" else lines

    def close(self) -> None:
        self._engines.clear()


def _engine(language: str) -> _Engine:
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

    # Downloaded ONNX models live in VisioFirm's cache, so nothing leaves the machine after the first use.
    models = Path(get_settings().cache_dir) / "models" / "rapidocr"
    models.mkdir(parents=True, exist_ok=True)
    try:
        recognised = LangRec(language)
    except ValueError:
        recognised = LangRec.EN
    params = {
        "Global.model_root_dir": str(models),
        "Det.ocr_version": OCRVersion.PPOCRV5,
        "Det.model_type": ModelType.MOBILE,
        "Cls.ocr_version": OCRVersion.PPOCRV5,
        "Cls.model_type": ModelType.MOBILE,
        "Rec.ocr_version": OCRVersion.PPOCRV5,
        "Rec.model_type": ModelType.MOBILE,
        "Rec.lang_type": recognised,
    }
    return cast(_Engine, RapidOCR(params=params))
