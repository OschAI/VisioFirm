"""The adapters of the OCR engines, each against a stand-in for its library."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import ocr_fixtures
import pytest
from PIL import Image

engine = ocr_fixtures.engine


# -------------------------------------------------------------------- engines
def test_the_rapidocr_adapter_uses_pp_ocrv5_and_the_cache(monkeypatch, tmp_path):
    import sys
    import types
    from enum import Enum

    from visiofirm.inference.ocr.rapid import RapidOcrEngine, rapidocr_language

    class FakeVersion(Enum):
        PPOCRV5 = "PP-OCRv5"

    class FakeModelType(Enum):
        MOBILE = "mobile"

    class FakeLang(Enum):
        EN = "en"
        LATIN = "latin"

    calls = []

    class FakeEngine:
        def __init__(self, params=None):
            self.params = params
            calls.append(params)

        def __call__(self, image):
            points = [[10, 10], [110, 10], [110, 40], [10, 40]]
            return types.SimpleNamespace(
                boxes=np.array([points], dtype=float), txts=("hello world",), scores=(0.9,)
            )

    fake = types.ModuleType("rapidocr")
    fake.RapidOCR = FakeEngine
    fake.OCRVersion = FakeVersion
    fake.ModelType = FakeModelType
    fake.LangRec = FakeLang
    monkeypatch.setitem(sys.modules, "rapidocr", fake)
    monkeypatch.setenv("VISIOFIRM_CACHE_DIR", str(tmp_path))

    engine = RapidOcrEngine()
    lines = engine.read(Image.new("RGB", (200, 100)), languages=["fr-FR"], granularity="line")
    assert [(b.text, b.confidence) for b in lines] == [("hello world", 0.9)]
    assert lines[0].box == (10.0, 10.0, 100.0, 30.0)
    assert calls and calls[0]["Det.ocr_version"] is FakeVersion.PPOCRV5
    assert calls[0]["Rec.ocr_version"] is FakeVersion.PPOCRV5
    assert calls[0]["Rec.lang_type"] is FakeLang.LATIN
    assert Path(calls[0]["Global.model_root_dir"]).parts[-2:] == ("models", "rapidocr")

    words = engine.read(Image.new("RGB", (200, 100)), languages=["en"], granularity="word")
    assert [w.text for w in words] == ["hello", "world"]
    assert calls[-1]["Rec.lang_type"] is FakeLang.EN
    assert rapidocr_language(["de"]) == "latin" and rapidocr_language(["fr"]) == "latin"
    assert rapidocr_language(["zh-CN"]) == "ch" and rapidocr_language(["ja"]) == "ch"
    assert rapidocr_language(["ru"]) == "eslav" and rapidocr_language(["en-US"]) == "en"
    assert rapidocr_language([]) == "en"


def test_the_tesseract_adapter_groups_words_lines_and_blocks(tmp_path):
    from visiofirm.inference.ocr.tesseract import TesseractEngine, tesseract_language

    (tmp_path / "page.tsv").write_text(
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t10\t20\t40\t16\t90\tHéllo\n"
        "5\t1\t1\t1\t1\t2\t55\t20\t30\t16\t80\tWorld\n"
        "5\t1\t1\t1\t2\t1\t10\t50\t20\t16\t40\t###\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        script = tmp_path / "fake-tesseract.cmd"
        script.write_text('@type "%~dp0page.tsv"\n')
    else:
        script = tmp_path / "fake-tesseract"
        script.write_text('#!/bin/sh\ncat "$(dirname "$0")/page.tsv"\n')
        script.chmod(0o755)
    engine = TesseractEngine(binary=str(script))
    image = Image.new("RGB", (120, 90))

    lines = engine.read(image, languages=["en"], granularity="line")
    assert [(box.text, round(box.confidence, 2)) for box in lines] == [
        ("Héllo World", 0.85),
        ("###", 0.4),
    ]
    assert lines[0].box == (10.0, 20.0, 75.0, 16.0)
    words = engine.read(image, languages=["en"], granularity="word")
    assert [box.text for box in words] == ["Héllo", "World", "###"]
    blocks = engine.read(image, languages=["en"], granularity="block")
    assert len(blocks) == 1 and blocks[0].text == "Héllo World\n###"
    assert tesseract_language(["fr-FR", "zh", "en"]) == "fra+chi_sim+eng"
    assert tesseract_language([]) == "eng"


def test_the_doctr_adapter_walks_pages_blocks_lines_and_words(monkeypatch):
    import sys
    import types

    from visiofirm.inference.ocr.doctr import DocTrEngine

    class Word:
        def __init__(self, value, confidence, x1, y1, x2, y2):
            self.value = value
            self.confidence = confidence
            self.geometry = ((x1, y1), (x2, y2))

    class Line:
        def __init__(self, words):
            self.words = words

    class Block:
        def __init__(self, lines):
            self.lines = lines

    class Page:
        def __init__(self, blocks):
            self.blocks = blocks

    class Result:
        pages = [
            Page(
                [
                    Block(
                        [
                            Line(
                                [
                                    Word("Hello", 0.9, 0.1, 0.1, 0.4, 0.2),
                                    Word("World", 0.7, 0.45, 0.1, 0.9, 0.2),
                                ]
                            ),
                            Line([Word("Next", 0.8, 0.1, 0.4, 0.3, 0.5)]),
                        ]
                    )
                ]
            )
        ]

    class Predictor:
        def __call__(self, images):
            assert len(images) == 1 and images[0].shape == (100, 200, 3)
            return Result()

    models = types.ModuleType("doctr.models")
    models.ocr_predictor = lambda pretrained=True: Predictor()
    doctr = types.ModuleType("doctr")
    doctr.__path__ = []
    doctr.models = models
    monkeypatch.setitem(sys.modules, "doctr", doctr)
    monkeypatch.setitem(sys.modules, "doctr.models", models)

    engine = DocTrEngine()
    image = Image.new("RGB", (200, 100))
    lines = engine.read(image, languages=["en"], granularity="line")
    assert [(line.text, round(line.confidence, 2)) for line in lines] == [
        ("Hello World", 0.8),
        ("Next", 0.8),
    ]
    assert lines[0].box == pytest.approx((20.0, 10.0, 160.0, 10.0))
    blocks = engine.read(image, languages=["en"], granularity="block")
    assert [(block.text, block.box) for block in blocks] == [("Hello World\nNext", (20.0, 10.0, 160.0, 40.0))]
    words = engine.read(image, languages=["en"], granularity="word")
    assert [word.text for word in words] == ["Hello", "World", "Next"]
