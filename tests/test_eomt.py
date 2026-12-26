"""EoMT's queries as a class map: a tiny model with random weights, and queries whose answer is known."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

torch = pytest.importorskip("torch", reason="needs the inference extra")
transformers = pytest.importorskip("transformers", reason="needs the inference extra")

from visiofirm.errors import OutOfGpuMemory  # noqa: E402
from visiofirm.inference import semantic  # noqa: E402
from visiofirm.inference.eomt import EomtScene, windows  # noqa: E402
from visiofirm.inference.registry import SEMANTIC_MODELS  # noqa: E402
from visiofirm.services.runs import library_version  # noqa: E402

SIDE = 32
NAMES = ["pavement-merged", "wall-brick", "wall-other-merged", "sky-other-merged"]
SURE = 20.0  # a logit whose sigmoid or softmax is as good as 1


def _saved(folder: Path, *, split: bool) -> str:
    torch.manual_seed(0)
    config = transformers.EomtConfig(
        hidden_size=16,
        num_hidden_layers=2,
        num_attention_heads=2,
        num_blocks=1,
        num_queries=5,
        image_size=SIDE,
        patch_size=8,
        id2label=dict(enumerate(NAMES)),
    )
    transformers.EomtForUniversalSegmentation(config).save_pretrained(folder)
    size = {"shortest_edge": SIDE, "longest_edge": None if split else SIDE}
    transformers.EomtImageProcessor(size=size, do_split_image=split, do_pad=not split).save_pretrained(folder)
    return str(folder)


@pytest.fixture(params=[False, True], ids=["whole", "windows"])
def path(request, tmp_path) -> str:
    return _saved(tmp_path, split=request.param)


def _noise(width: int, height: int) -> Image.Image:
    pixels = np.random.default_rng(0).integers(0, 255, (height, width, 3), dtype=np.uint8)
    return Image.fromarray(pixels)


@pytest.mark.parametrize("size", [(48, 48), (64, 48), (48, 64), (400, 20), (20, 400), (1500, 900), (1, 1)])
def test_the_map_is_as_large_as_the_picture(path, size) -> None:
    found = EomtScene(path, device="cpu").predict(_noise(*size))
    assert found.classes.shape == size[::-1]
    assert found.scores.keys() == set(np.unique(found.classes))
    assert all(0 < score <= 1 for score in found.scores.values())


def test_the_classes_are_those_transformers_finds(tmp_path) -> None:
    path = _saved(tmp_path, split=True)
    picture = _noise(100, 60)
    scene = EomtScene(path, device="cpu")
    processor = transformers.EomtImageProcessor.from_pretrained(path)
    inputs = processor(images=picture, return_tensors="pt")
    with torch.inference_mode():
        out = transformers.EomtForUniversalSegmentation.from_pretrained(path).eval()(**inputs)
    scores = processor.post_process_semantic_segmentation(
        out, target_sizes=[(60, 100)], return_segmentation_scores=True
    )[0].segmentation_scores
    folded = torch.stack([scores[0], scores[1] + scores[2], scores[3]]).argmax(dim=0).numpy()
    # Cut before resizing here, after it there.
    assert (scene.predict(picture).classes == folded).mean() > 0.95


class Queries:
    """Finds a brick wall, another wall over it and a sky, each over some columns of what it is shown."""

    def __init__(self, *found: tuple[int, slice, float]) -> None:
        self.found = found

    def __call__(self, pixel_values):
        masks = torch.full((1, len(self.found), SIDE, SIDE), -SURE)
        classes = torch.zeros((1, len(self.found), len(NAMES) + 1))
        for query, (name, columns, probability) in enumerate(self.found):
            masks[0, query, :, columns] = SURE
            classes[0, query] = torch.full((len(NAMES) + 1,), 1e-9).log()
            classes[0, query, name] = torch.tensor(probability).log()
            classes[0, query, -1] = torch.tensor(1 - probability + 1e-9).log()  # "nothing"
        return SimpleNamespace(masks_queries_logits=masks, class_queries_logits=classes)


def _scene(tmp_path, monkeypatch, model) -> EomtScene:
    scene = EomtScene(_saved(tmp_path, split=False), device="cpu")
    monkeypatch.setattr(scene, "_model", model)
    return scene


def test_a_class_is_as_sure_as_its_pixels_on_average(tmp_path, monkeypatch) -> None:
    left, right = slice(0, 16), slice(16, SIDE)
    model = Queries((1, left, 0.5), (2, left, 0.4), (3, right, 0.6))
    found = _scene(tmp_path, monkeypatch, model).predict(_noise(SIDE, SIDE))
    assert found.names == {0: "pavement;sidewalk", 1: "wall", 2: "sky"}
    assert (found.classes[:, :16] == 1).all() and (found.classes[:, 16:] == 2).all()
    # The two kinds of wall are one class; what is "nothing" makes the sky less sure.
    assert found.scores == pytest.approx({1: 0.9, 2: 0.6}, abs=1e-3)


def test_overlapping_masks_never_pass_a_probability_of_one(tmp_path, monkeypatch) -> None:
    everywhere = slice(0, SIDE)
    model = Queries((3, everywhere, 0.9), (3, everywhere, 0.9), (0, everywhere, 0.2))
    found = _scene(tmp_path, monkeypatch, model).predict(_noise(SIDE, SIDE))
    assert found.scores == pytest.approx({2: 0.9}, abs=1e-3)  # 1.8 of the 2.0 there are


def test_the_padding_of_a_tall_picture_is_taken_off(tmp_path, monkeypatch) -> None:
    # 20 x 40 fills the left half of the square, so the sky in the right half is over padding.
    model = Queries((0, slice(0, 16), 0.9), (3, slice(16, SIDE), 0.9))
    found = _scene(tmp_path, monkeypatch, model).predict(_noise(20, 40))
    assert set(np.unique(found.classes)) == {0}


def test_a_full_graphics_card_is_said(tmp_path, monkeypatch) -> None:
    def full(pixel_values):
        raise RuntimeError("MPS backend out of memory")

    with pytest.raises(OutOfGpuMemory):
        _scene(tmp_path, monkeypatch, full).predict(_noise(SIDE, SIDE))


@pytest.mark.parametrize(("width", "height"), [(100, 30), (30, 100), (1000, 7), (61, 30)])
def test_squares_cover_a_long_picture(width, height) -> None:
    covered = np.zeros((height, width), dtype=int)
    boxes = list(windows(width, height, 2.0))
    for left, top, right, bottom in boxes:
        assert right - left == bottom - top == min(width, height)
        covered[top:bottom, left:right] += 1
    assert covered.min() == 1
    assert len(boxes) == -(-max(width, height) // min(width, height))


def test_a_photograph_is_one_window() -> None:
    assert list(windows(640, 480, 2.0)) == [(0, 0, 640, 480)]
    assert list(windows(480, 480, 1.0)) == [(0, 0, 480, 480)]
    assert len(list(windows(640, 480, 1.0))) == 2


@pytest.mark.parametrize("name", ["eomt-small-coco", "eomt-large-ade"])
def test_the_names_load_eomt(tmp_path, monkeypatch, name) -> None:
    monkeypatch.setitem(SEMANTIC_MODELS, name, _saved(tmp_path, split=False))
    assert semantic.is_semantic(name)
    assert isinstance(semantic.load_semantic(name, device="cpu"), EomtScene)
    assert library_version(name) == library_version("segformer-b0-ade") is not None
