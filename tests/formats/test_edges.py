"""What the seeded projects cannot show: a text that reaches over the picture, and how a difference is told."""

from __future__ import annotations

from dataclasses import replace

import pytest
from PIL import Image

from formats import golden
from formats.projects import empty_project
from formats.shapes import OBJECTS
from formats.test_round_trip import exported
from visiofirm.domain import BBox


def test_the_crop_of_a_text_ends_at_the_picture(tmp_path) -> None:
    text = OBJECTS["text_region"][0][0]
    over = [BBox(-4, -3, 12, 10), BBox(24, 18, 20, 30), BBox(40, 2, 5, 5)]  # the last one is beside it
    repo = empty_project("text_region", "image")
    drawn = [replace(text, box=box, reading_order=n) for n, box in enumerate(over, start=1)]
    repo.annotations.replace(repo.images.named("plain.png").image_id, drawn, user_id=None)
    folder = exported(repo, "PADDLEOCR", tmp_path)
    crops = sorted(folder.rglob("rec/crops/**/*.jpg"))
    assert [(path.stem, Image.open(path).size) for path in crops] == [
        ("plain_1", (8, 7)),
        ("plain_2", (8, 6)),
    ]


def test_a_difference_names_the_file_and_shows_the_lines(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(golden, "GOLDEN", tmp_path)
    monkeypatch.delenv("VF_UPDATE_GOLDEN", raising=False)
    (tmp_path / "X.txt").write_text(
        "a.zip\n==== one.txt\nsame\n==== two.txt\n1 car\n2 bus\n", encoding="utf-8"
    )
    with pytest.raises(pytest.fail.Exception) as told:
        golden.compare("X", "a.zip\n==== one.txt\nsame\n==== two.txt\n1 car\n3 bus\n")
    message = str(told.value)
    assert message.startswith("X differs first in: two.txt")
    assert "-2 bus\n+3 bus" in message and "VF_UPDATE_GOLDEN=1" in message
