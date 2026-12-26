"""Tesseract through its command line, whose TSV gives each word with its line and block."""

from __future__ import annotations

import csv
import shutil
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path

from PIL import Image

from visiofirm.config import get_settings
from visiofirm.errors import InferenceFailed, ModelUnavailable
from visiofirm.inference.failures import running
from visiofirm.inference.ocr.reading import TextBox, Word, grouped

_LANGUAGES = {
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
_WORD = "5"  # the level of a word's row


def tesseract_language(codes: Sequence[str]) -> str:
    lang = []
    for code in codes or ["en"]:
        base = code.split("-")[0].lower()
        lang.append(_LANGUAGES.get(base, base if len(base) == 3 else "eng"))
    return "+".join(dict.fromkeys(lang))


class TesseractEngine:
    name = "tesseract"

    def __init__(self, binary: str | None = None) -> None:
        found = binary or shutil.which("tesseract")
        if not found:
            raise ModelUnavailable(
                "Tesseract is not installed", missing=["tesseract"], hint="install tesseract-ocr"
            )
        self.binary = found

    def read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
        scratch = Path(get_settings().tmp_dir)
        scratch.mkdir(parents=True, exist_ok=True)
        language = tesseract_language(languages)
        with running("Tesseract"), tempfile.TemporaryDirectory(dir=scratch) as folder:
            page = Path(folder, "page.png")
            image.save(page)
            completed = subprocess.run(
                [self.binary, str(page), "stdout", "-l", language, "--psm", "3", "tsv"],
                capture_output=True,
                encoding="utf-8",  # what Tesseract writes on every system
                errors="replace",
                timeout=120,
                check=False,
            )
            said = completed.stderr.strip()[:500]
            if "Failed loading language" in said:
                raise ModelUnavailable(
                    f"Tesseract has no data for {language!r}",
                    hint="install that language of Tesseract's, or read with another engine",
                )
            if completed.returncode != 0:
                raise InferenceFailed("Tesseract refused this image") from RuntimeError(said)
        return grouped(_words(completed.stdout), granularity)

    def close(self) -> None: ...


def _words(tsv: str) -> Iterator[Word]:
    # Tesseract quotes nothing: a quotation mark is a character it read.
    for row in csv.DictReader(tsv.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] != _WORD or not (text := (row["text"] or "").strip()):
            continue
        confidence = float(row["conf"])
        if confidence < 0:
            continue
        block = (row["block_num"], row["par_num"])
        x, y, width, height = (float(row[name]) for name in ("left", "top", "width", "height"))
        box = (x, y, max(1e-3, width), max(1e-3, height))
        yield Word(text, confidence / 100, box, line=row["line_num"], block=block)
