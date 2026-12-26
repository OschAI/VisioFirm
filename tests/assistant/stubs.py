"""Models that answer at once, so that the tools which use one can be called without its weights."""

from __future__ import annotations

import shutil

import numpy as np
import pytest

from tests.fake_models import read_with
from tests.ocr_fixtures import FakeOcr


class Embeds:
    """Stands in for CLIP: every picture and every text is the same direction."""

    def images(self, pictures: list) -> np.ndarray:
        return np.ones((len(pictures), 4), np.float32) / 2

    def text(self, query: str) -> np.ndarray:
        return np.ones(4, np.float32) / 2


def stub_models(patch: pytest.MonkeyPatch) -> None:
    from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D
    from visiofirm.inference import depth as depth_model
    from visiofirm.inference import registry
    from visiofirm.services import click_segment, detect, similarity
    from visiofirm.services.depth import lifting
    from visiofirm.services.preannotate import running

    box = Annotation(
        label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 9, 9), confidence=0.8, origin="model:stub"
    )
    mask = np.zeros((60, 60), dtype=bool)
    mask[10:30, 20:50] = True
    clicked = click_segment.ClickResult(mask=mask, score=0.9, backend="stub")
    lifted = Box3D(cx=0.1, cy=0.2, cz=3.0, length=1.0, width=0.8, height=0.5, yaw=0.3)
    metres = np.linspace(1, 9, 3600, dtype=np.float32).reshape(60, 60)
    patch.setattr(detect, "detect", lambda *args, **how: [box])
    patch.setattr(running, "run_preannotation", lambda *args, **how: {"processed": 0})
    patch.setattr(click_segment.SEGMENTER, "click", lambda *args, **how: clicked)
    for lift in ("lift_object", "lift_mask", "lift_rect"):
        patch.setattr(lifting, lift, lambda *args, **how: lifted)
    patch.setattr(
        depth_model, "estimate", lambda image, *, model, device=None: depth_model.DepthMap(metres, model)
    )
    # Tesseract is a program of the system: whether this one has it is not what a tool answers.
    which = shutil.which
    patch.setattr(
        registry.shutil, "which", lambda name, **how: name if name == "tesseract" else which(name, **how)
    )
    read_with(patch, FakeOcr())
    patch.setattr(similarity, "embedder", Embeds)
