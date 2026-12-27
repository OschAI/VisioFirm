"""Loading an OCR engine by name; one of each at a time, shared by whoever reads."""

from __future__ import annotations

from contextlib import AbstractContextManager

from visiofirm.errors import NotInstalled
from visiofirm.inference.failures import loading
from visiofirm.inference.loaded import Shared
from visiofirm.inference.ocr.reading import TextReader
from visiofirm.inference.registry import OCR_ENGINES, resolve_ocr

_READERS: Shared[TextReader] = Shared()


def load_engine(name: str) -> TextReader:
    """The engine called ``name``, installed or refused with what is missing."""
    spec = next(spec for spec in OCR_ENGINES if spec.name == name)
    if spec.missing:
        raise NotInstalled(
            f"OCR engine {name!r} is not installed here: {spec.hint()}",
            missing=spec.missing,
            hint=spec.hint(),
        )
    with loading(spec.label):
        if name == "rapidocr":
            from visiofirm.inference.ocr.rapid import RapidOcrEngine

            return RapidOcrEngine()
        if name == "doctr":
            from visiofirm.inference.ocr.doctr import DocTrEngine

            return DocTrEngine()
        from visiofirm.inference.ocr.tesseract import TesseractEngine

        return TesseractEngine()


def borrow_engine(name: str = "auto", *, keep: float = 0.0) -> AbstractContextManager[TextReader]:
    """The engine ``name`` stands for (``auto``: the best installed), kept ``keep`` seconds after its last use."""
    resolved = resolve_ocr(name)
    return _READERS.borrow(resolved, lambda: load_engine(resolved), keep=keep)
