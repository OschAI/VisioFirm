"""Local OCR engines: RapidOCR (PP-OCRv5 ONNX), docTR and Tesseract.

Each engine answers the same question: what text is on this image (or in this
region), as a list of :class:`TextBox` values in image pixels. Nothing leaves
the machine; RapidOCR's ONNX models and docTR's weights download on first use
into VisioFirm's cache.
"""

from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import threading
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from visiofirm.errors import InferenceFailed
from visiofirm.inference.registry import _OCR_BY_NAME, OCR_HINT, resolve_ocr


@dataclass(frozen=True, slots=True)
class TextBox:
    """One piece of text the engine read, in image pixels."""

    text: str
    confidence: float
    # [x, y, width, height] (axis-aligned bounds).
    box: tuple[float, float, float, float]
    # Four corners, flat [x0, y0, x1, y1, x2, y2, x3, y3].
    polygon: tuple[float, ...]
    rotation: float = 0.0


def _box_from_points(points: Sequence[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x, y = min(xs), min(ys)
    return (x, y, max(1e-3, max(xs) - x), max(1e-3, max(ys) - y))


def _text_box(text: str, confidence: float, points: Sequence[tuple[float, float]]) -> TextBox | None:
    # Collapse whitespace within a line, keeping a block's lines apart.
    text = "\n".join(" ".join(line.split()) for line in str(text).splitlines() if line.strip())
    if not text:
        return None
    box = _box_from_points(points)
    # Rotation from the top edge, for a turned line.
    (x0, y0), (x1, y1) = points[0], points[1]
    angle = float(np.degrees(np.arctan2(y1 - y0, x1 - x0))) if len(points) >= 2 else 0.0
    if abs(angle) < 0.5 or abs(abs(angle) - 180) < 0.5:
        angle = 0.0
    return TextBox(
        text=text,
        confidence=max(0.0, min(1.0, float(confidence))),
        box=box,
        polygon=tuple(float(v) for p in points for v in p),
        rotation=angle,
    )


def _rect_box(text: str, confidence: float, box: tuple[float, float, float, float]) -> TextBox | None:
    x, y, w, h = box
    return _text_box(text, confidence, [(x, y), (x + w, y), (x + w, y + h), (x, y + h)])


def _split_words(box: TextBox) -> list[TextBox]:
    """Split a line into word boxes proportionally to their characters."""
    words = box.text.split()
    if len(words) <= 1:
        return [box]
    x, y, w, h = box.box
    total = sum(len(w) for w in words) + len(words) - 1
    found: list[TextBox] = []
    offset = 0
    for word in words:
        start = offset / total
        width = len(word) / total
        offset += len(word) + 1
        piece = _rect_box(word, box.confidence, (x + w * start, y, max(1.0, w * width), h))
        if piece is not None:
            found.append(piece)
    return found


def _shift(found: list[TextBox], dx: float, dy: float) -> list[TextBox]:
    if not dx and not dy:
        return found
    return [
        TextBox(
            text=b.text,
            confidence=b.confidence,
            box=(b.box[0] + dx, b.box[1] + dy, b.box[2], b.box[3]),
            polygon=tuple(v + (dx if i % 2 == 0 else dy) for i, v in enumerate(b.polygon)),
            rotation=b.rotation,
        )
        for b in found
    ]


def _within(b: TextBox, bounds: tuple[float, float, float, float]) -> TextBox:
    """The box cut to ``bounds`` (left, top, right, bottom), which its middle is in."""
    left, top, right, bottom = bounds
    x, y = max(left, b.box[0]), max(top, b.box[1])
    return TextBox(
        text=b.text,
        confidence=b.confidence,
        box=(
            x,
            y,
            max(1e-3, min(right, b.box[0] + b.box[2]) - x),
            max(1e-3, min(bottom, b.box[1] + b.box[3]) - y),
        ),
        polygon=tuple(
            min(right, max(left, v)) if i % 2 == 0 else min(bottom, max(top, v))
            for i, v in enumerate(b.polygon)
        ),
        rotation=b.rotation,
    )


def reading_order(boxes: Sequence[TextBox]) -> list[TextBox]:
    """Top to bottom, left to right: rows are bands as tall as the median text box."""
    if not boxes:
        return []
    heights = sorted(b.box[3] for b in boxes)
    band = max(8.0, heights[len(heights) // 2] * 0.6)

    def key(b: TextBox) -> tuple[int, float, float]:
        cy = b.box[1] + b.box[3] / 2
        return (int(cy // band), b.box[0], b.box[1])

    return sorted(boxes, key=key)


# Around a region, as a share of its shorter side: half the height of a line drawn tight.
REGION_MARGIN = 0.5


class OcrEngine(ABC):
    """What every OCR backend answers."""

    name = "ocr"

    @abstractmethod
    def _read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        """Read ``image`` (already cropped to the region, when one was given)."""

    def read(
        self,
        image: Image.Image,
        *,
        region: tuple[float, float, float, float] | None = None,
        languages: Sequence[str] = (),
        granularity: str = "line",
    ) -> list[TextBox]:
        """The text of ``image``, or of ``region`` ([x, y, width, height]) in it."""
        if region is None:
            return reading_order(self._read(image, languages=languages, granularity=granularity))
        x, y, w, h = region
        left, top = max(0.0, x), max(0.0, y)
        right, bottom = min(float(image.width), x + w), min(float(image.height), y + h)
        if round(right) <= round(left) or round(bottom) <= round(top):
            return []
        # The text detectors find nothing in a crop that touches the letters, so
        # they get some of the picture around it. What they read there is not
        # the region's: a neighbouring line has its middle outside.
        margin = REGION_MARGIN * min(right - left, bottom - top)
        crop = (
            max(0, round(left - margin)),
            max(0, round(top - margin)),
            min(image.width, round(right + margin)),
            min(image.height, round(bottom + margin)),
        )
        found = self._read(image.crop(crop), languages=languages, granularity=granularity)
        return [
            _within(box, (left, top, right, bottom))
            for box in _shift(reading_order(found), float(crop[0]), float(crop[1]))
            if left <= box.box[0] + box.box[2] / 2 <= right and top <= box.box[1] + box.box[3] / 2 <= bottom
        ]

    def close(self) -> None:
        """Release model memory. Idempotent."""

    def __enter__(self) -> OcrEngine:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


# ---------------------------------------------------------------- RapidOCR
# BCP-47 primary subtags to the PP-OCRv5 recognition models RapidOCR ships.
_RAPIDOCR_LANGS = {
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


def rapidocr_language(codes: Sequence[str]) -> str:
    """The RapidOCR recognition language for a BCP-47 code; Latin scripts share one model."""
    if not codes:
        return "en"
    base = codes[0].split("-")[0].lower()
    return _RAPIDOCR_LANGS.get(base, "latin")


class RapidOcrEngine(OcrEngine):
    """PP-OCRv5 ONNX through RapidOCR: Apache-2.0 code and models, fast on CPU."""

    name = "rapidocr"

    def __init__(self) -> None:
        try:
            import rapidocr  # noqa: F401
        except ImportError:
            raise InferenceFailed("RapidOCR is not installed", missing=["rapidocr"], hint=OCR_HINT) from None
        self._engines: dict[str, object] = {}

    def _load(self, language: str) -> object:
        if language in self._engines:
            return self._engines[language]
        try:
            from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
        except ImportError as exc:
            raise InferenceFailed("RapidOCR is not installed", hint=OCR_HINT, cause=str(exc)) from None
        # Downloaded ONNX models live in VisioFirm's cache, so nothing leaves the machine after the first use.
        from visiofirm.config import get_settings

        models = Path(get_settings().cache_dir) / "models" / "rapidocr"
        models.mkdir(parents=True, exist_ok=True)
        try:
            lang = LangRec(language)
        except ValueError:
            lang = LangRec.EN
        params = {
            "Global.model_root_dir": str(models),
            "Det.ocr_version": OCRVersion.PPOCRV5,
            "Det.model_type": ModelType.MOBILE,
            "Cls.ocr_version": OCRVersion.PPOCRV5,
            "Cls.model_type": ModelType.MOBILE,
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.model_type": ModelType.MOBILE,
            "Rec.lang_type": lang,
        }
        try:
            engine = RapidOCR(params=params)
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed(
                "Could not load RapidOCR's PP-OCRv5 models", hint=OCR_HINT, cause=str(exc)
            ) from exc
        self._engines[language] = engine
        return engine

    @staticmethod
    def _as_rgb(image: Image.Image) -> np.ndarray:
        return np.asarray(image.convert("RGB"))

    def _read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        engine = self._load(rapidocr_language(languages))
        try:
            result = engine(self._as_rgb(image))  # type: ignore[operator]
        except Exception as exc:  # noqa: BLE001 - surfaced as a typed error
            raise InferenceFailed("RapidOCR failed to read this image", cause=str(exc)) from exc
        entries = _rapidocr_entries(result)
        found: list[TextBox] = []
        for box_points, text, score in entries:
            built = _text_box(text, score, box_points)
            if built is None:
                continue
            if granularity == "word":
                found.extend(_split_words(built))
            else:
                found.append(built)
        return found


def _rapidocr_entries(result: object) -> list[tuple[list[tuple[float, float]], str, float]]:
    """Normalise RapidOCR 3's output object and the older ``(list, elapsed)`` tuple."""
    # v3: attributes boxes (N, 4, 2), txts, scores.
    boxes = getattr(result, "boxes", None)
    txts = getattr(result, "txts", None)
    scores = getattr(result, "scores", None)
    if boxes is not None and txts is not None:
        scores_list = list(scores) if scores is not None else []
        return [
            (
                [(float(p[0]), float(p[1])) for p in np.asarray(box).reshape(-1, 2)],
                str(text),
                float(scores_list[index] or 0.0) if index < len(scores_list) else 0.0,
            )
            for index, (box, text) in enumerate(zip(boxes, txts, strict=False))
        ]
    # legacy rapidocr_onnxruntime: (list of [box, text, score], elapsed).
    entries: list[tuple[list[tuple[float, float]], str, float]] = []
    raw = result[0] if isinstance(result, tuple) else result
    for item in raw or []:
        if isinstance(item, (list, tuple)) and len(item) >= 3:
            points = [(float(p[0]), float(p[1])) for p in item[0]]
            entries.append((points, str(item[1]), float(item[2])))
    return entries


# ------------------------------------------------------------------- docTR
class DocTrEngine(OcrEngine):
    """docTR on PyTorch: document lines and words, grouped as asked."""

    name = "doctr"

    def __init__(self) -> None:
        self._model: object | None = None

    def _load(self) -> object:
        if self._model is None:
            try:
                from doctr.models import ocr_predictor
            except ImportError as exc:
                raise InferenceFailed(
                    "docTR is not installed; it needs the [inference] extra",
                    missing=["doctr"],
                    hint="pip install 'visiofirm[inference]'",
                    cause=str(exc),
                ) from None
            from visiofirm.config import get_settings

            os.environ.setdefault("DOCTR_CACHE_DIR", str(Path(get_settings().cache_dir) / "models" / "doctr"))
            try:
                self._model = ocr_predictor(pretrained=True)
            except Exception as exc:  # noqa: BLE001
                raise InferenceFailed("Could not load docTR's weights", cause=str(exc)) from exc
        return self._model

    def _read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        model = self._load()
        width, height = image.size
        try:
            result = model([np.asarray(image.convert("RGB"))])  # type: ignore[operator]
        except Exception as exc:  # noqa: BLE001
            raise InferenceFailed("docTR failed to read this image", cause=str(exc)) from exc
        found: list[TextBox] = []
        for page in getattr(result, "pages", []):
            for block in getattr(page, "blocks", []):
                block_boxes: list[TextBox] = []
                for line in getattr(block, "lines", []):
                    words: list[TextBox] = []
                    for word in getattr(line, "words", []):
                        (x1, y1), (x2, y2) = word.geometry
                        box = (
                            x1 * width,
                            y1 * height,
                            max(1e-3, (x2 - x1) * width),
                            max(1e-3, (y2 - y1) * height),
                        )
                        built = _rect_box(str(word.value), float(getattr(word, "confidence", 1.0)), box)
                        if built is not None:
                            words.append(built)
                    if not words:
                        continue
                    if granularity == "word":
                        found.extend(words)
                        continue
                    x = min(w.box[0] for w in words)
                    y = min(w.box[1] for w in words)
                    right = max(w.box[0] + w.box[2] for w in words)
                    bottom = max(w.box[1] + w.box[3] for w in words)
                    score = float(np.mean([w.confidence for w in words]))
                    joined = _rect_box(" ".join(w.text for w in words), score, (x, y, right - x, bottom - y))
                    if joined is not None:
                        if granularity == "block":
                            block_boxes.append(joined)
                        else:
                            found.append(joined)
                if granularity == "block" and block_boxes:
                    x = min(item.box[0] for item in block_boxes)
                    y = min(item.box[1] for item in block_boxes)
                    right = max(item.box[0] + item.box[2] for item in block_boxes)
                    bottom = max(item.box[1] + item.box[3] for item in block_boxes)
                    score = float(np.mean([item.confidence for item in block_boxes]))
                    text = "\n".join(item.text for item in block_boxes)
                    joined = _rect_box(text, score, (x, y, right - x, bottom - y))
                    if joined is not None:
                        found.append(joined)
        return found


# --------------------------------------------------------------- Tesseract
TESSERACT_LANGUAGES = {
    "en": "eng",
    "fr": "fra",
    "de": "deu",
    "es": "spa",
    "it": "ita",
    "pt": "por",
    "nl": "nld",
    "ar": "ara",
    "ru": "rus",
    "zh": "chi_sim",
    "ja": "jpn",
    "ko": "kor",
    "hi": "hin",
}


def tesseract_language(codes: Sequence[str]) -> str:
    lang = []
    for code in codes or ["en"]:
        base = code.split("-")[0].lower()
        lang.append(TESSERACT_LANGUAGES.get(base, base if len(base) == 3 else "eng"))
    return "+".join(dict.fromkeys(lang))


class TesseractEngine(OcrEngine):
    """Tesseract through its CLI: TSV words grouped as words, lines or blocks."""

    name = "tesseract"

    def __init__(self, binary: str | None = None) -> None:
        found = binary or shutil.which("tesseract")
        if not found:
            raise InferenceFailed(
                "Tesseract is not installed", missing=["tesseract"], hint="install tesseract-ocr"
            )
        self.binary = found

    def _read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        from visiofirm.config import get_settings

        tmp = Path(get_settings().tmp_dir)
        tmp.mkdir(parents=True, exist_ok=True)
        path = tmp / f"ocr-{os.getpid()}-{id(image)}.png"
        try:
            image.convert("RGB").save(path, format="PNG")
            completed = subprocess.run(
                [self.binary, str(path), "stdout", "-l", tesseract_language(languages), "--psm", "3", "tsv"],
                capture_output=True,
                encoding="utf-8",  # what Tesseract writes on every system
                errors="replace",
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise InferenceFailed("Tesseract failed to run", cause=str(exc)) from exc
        finally:
            path.unlink(missing_ok=True)
        if completed.returncode != 0:
            raise InferenceFailed(
                "Tesseract refused this image",
                cause=(completed.stderr or "").strip()[:500],
            )
        return _tesseract_boxes(completed.stdout, granularity)


def _tesseract_boxes(tsv: str, granularity: str) -> list[TextBox]:
    words: list[dict[str, object]] = []
    reader = csv.DictReader(io.StringIO(tsv), delimiter="\t")
    for row in reader:
        try:
            level = int(row.get("level") or 0)
        except ValueError:
            continue
        if level != 5:
            continue
        text = (row.get("text") or "").strip()
        try:
            confidence = float(row.get("conf") or -1)
        except ValueError:
            confidence = -1
        if not text or confidence < 0:
            continue
        try:
            left, top = float(row["left"]), float(row["top"])
            width, height = float(row["width"]), float(row["height"])
        except (KeyError, TypeError, ValueError):
            continue
        words.append(
            {
                "text": text,
                "conf": confidence / 100.0,
                "box": (left, top, max(1e-3, width), max(1e-3, height)),
                "block": row.get("block_num", "0"),
                "par": row.get("par_num", "0"),
                "line": row.get("line_num", "0"),
            }
        )

    def combined(group: list[dict[str, object]], separator: str = " ") -> TextBox | None:
        boxes = [g["box"] for g in group]
        assert all(isinstance(b, tuple) for b in boxes)
        x = min(float(b[0]) for b in boxes)  # type: ignore[index]
        y = min(float(b[1]) for b in boxes)  # type: ignore[index]
        right = max(float(b[0]) + float(b[2]) for b in boxes)  # type: ignore[index]
        bottom = max(float(b[1]) + float(b[3]) for b in boxes)  # type: ignore[index]
        score = float(np.mean([float(g["conf"]) for g in group]))
        return _rect_box(separator.join(str(g["text"]) for g in group), score, (x, y, right - x, bottom - y))

    if granularity == "word":
        return [b for w in words if (b := _rect_box(str(w["text"]), float(w["conf"]), w["box"])) is not None]  # type: ignore[arg-type]
    if granularity == "block":
        blocks: dict[tuple[object, ...], dict[object, list[dict[str, object]]]] = {}
        for word in words:
            blocks.setdefault((word["block"], word["par"]), {}).setdefault(word["line"], []).append(word)
        found: list[TextBox] = []
        for by_line in blocks.values():
            line_boxes = [box for group in by_line.values() if (box := combined(group)) is not None]
            if not line_boxes:
                continue
            x = min(box.box[0] for box in line_boxes)
            y = min(box.box[1] for box in line_boxes)
            right = max(box.box[0] + box.box[2] for box in line_boxes)
            bottom = max(box.box[1] + box.box[3] for box in line_boxes)
            score = float(np.mean([box.confidence for box in line_boxes]))
            built = _rect_box("\n".join(box.text for box in line_boxes), score, (x, y, right - x, bottom - y))
            if built is not None:
                found.append(built)
        return found
    grouped: dict[tuple[object, ...], list[dict[str, object]]] = {}
    for word in words:
        grouped.setdefault((word["block"], word["par"], word["line"]), []).append(word)
    found = []
    for group in grouped.values():
        built = combined(group)
        if built is not None:
            found.append(built)
    return found


# ----------------------------------------------------------------- registry
_ENGINES: dict[str, OcrEngine] = {}
_lock = threading.Lock()


def load_engine(name: str = "auto") -> OcrEngine:
    """A shared engine instance for ``name`` (``auto`` picks the best installed)."""
    resolved = resolve_ocr(name)
    spec = _OCR_BY_NAME[resolved]
    if not spec.is_available:
        raise InferenceFailed(
            f"OCR engine {resolved!r} is not available", missing=spec.missing, hint=spec.hint()
        )
    with _lock:
        if resolved not in _ENGINES:
            _ENGINES[resolved] = {
                "rapidocr": RapidOcrEngine,
                "doctr": DocTrEngine,
                "tesseract": TesseractEngine,
            }[resolved]()
        return _ENGINES[resolved]


def shutdown() -> None:
    """Release every loaded engine."""
    for engine in _ENGINES.values():
        engine.close()
    _ENGINES.clear()


__all__ = [
    "DocTrEngine",
    "OcrEngine",
    "RapidOcrEngine",
    "TesseractEngine",
    "TextBox",
    "load_engine",
    "reading_order",
    "shutdown",
    "tesseract_language",
]
