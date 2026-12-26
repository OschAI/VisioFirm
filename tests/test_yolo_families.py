"""Which published YOLO weights go where, and oriented-box models in pre-annotation."""

from __future__ import annotations

import math
import os

import numpy as np
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("ultralytics", reason="YOLO needs the ultralytics extra")

from fake_models import seen  # noqa: E402
from PIL import Image  # noqa: E402
from ultralytics.engine.results import Results  # noqa: E402

from visiofirm.annotypes import get_type  # noqa: E402
from visiofirm.annotypes.coordinates import points_of  # noqa: E402
from visiofirm.domain import AnnotationKind, Box3D, SetupType  # noqa: E402
from visiofirm.errors import InferenceFailed, ValidationFailed  # noqa: E402
from visiofirm.inference import semantic, weights, yolo  # noqa: E402
from visiofirm.inference.depth import YoloDepth  # noqa: E402
from visiofirm.inference.semantic import YoloSemantic  # noqa: E402
from visiofirm.inference.yolo import Yolo, YoloDetector  # noqa: E402
from visiofirm.schemas.predictions import PreannotateRequest  # noqa: E402
from visiofirm.services.preannotate import running  # noqa: E402
from visiofirm.services.preannotate.choosing import choose  # noqa: E402
from visiofirm.services.preannotate.results import from_objects  # noqa: E402

PUBLISHED = {
    "yolo26n.pt",
    "yolo26n-seg.pt",
    "yolo26n-obb.pt",
    "yolo26n-cls.pt",
    "yolo26n-pose.pt",
    "yolo26n-text.pt",
    "yolo26n-sem-ade20k.pt",
    "yolo26n-objv1-150.pt",
    "yolo26n-objv1-seg.pt",
    "yoloe-26n-seg.pt",
    "yoloe-26n-seg-pf.pt",
    "yolov8s-worldv2.pt",
    "yolo_nas_s.pt",
}


@pytest.fixture
def published(monkeypatch):
    monkeypatch.setattr(weights, "known_models", lambda: set(PUBLISHED))


def test_every_yolo26_task_lands_in_its_own_list(published) -> None:
    # Open-vocabulary weights (YOLO-World, YOLOE) are offered only as such.
    assert set(weights.catalogue("detect")) == {"yolo26n.pt", "yolo26n-objv1-150.pt"}
    assert set(weights.catalogue("segment")) == {"yolo26n-seg.pt", "yolo26n-objv1-seg.pt"}
    assert set(weights.catalogue("obb")) == {"yolo26n-obb.pt", "yolo26n-text.pt"}
    assert weights.catalogue("classify") == ["yolo26n-cls.pt"]
    assert weights.catalogue("pose") == ["yolo26n-pose.pt"]


def test_open_vocabulary_is_yoloe_and_world_but_not_the_text_region_detectors(published) -> None:
    assert set(weights.catalogue("open_vocabulary")) == {
        "yoloe-26n-seg.pt",
        "yoloe-26n-seg-pf.pt",
        "yolov8s-worldv2.pt",
    }


def test_semantic_segmentation_heads_are_offered_nowhere(published) -> None:
    every = {
        n
        for task in ("detect", "segment", "obb", "classify", "pose", "open_vocabulary")
        for n in weights.catalogue(task)
    }
    assert "yolo26n-sem-ade20k.pt" not in every


class _Ultralytics:
    """A weight whose answer is an Ultralytics ``Results`` made of tensors."""

    def __init__(self, task: str, names: dict[int, str], **found: torch.Tensor) -> None:
        self.task, self.names, self.found = task, names, found
        self.model = None
        self.asked: dict[str, object] = {}

    def predict(self, source: object, **how: object) -> list[Results]:
        self.asked = {"source": source, **how}
        return [Results(np.zeros((160, 200, 3), np.uint8), "", self.names, **self.found)]


@pytest.fixture
def weight(monkeypatch):
    def install(model: _Ultralytics) -> _Ultralytics:
        monkeypatch.setattr(yolo, "get_or_download_model", lambda name: name)
        monkeypatch.setattr("ultralytics.models.YOLO", lambda path: model)
        return model

    return install


def _oriented(rows: list[tuple[float, ...]]) -> _Ultralytics:
    return _Ultralytics("obb", {0: "plane", 1: "ship"}, obb=torch.tensor(rows))


PICTURE = Image.new("RGB", (200, 160))


def test_an_oriented_model_keeps_its_angle_in_an_oriented_project(weight) -> None:
    weight(
        _oriented([(100, 80, 40, 20, math.radians(30), 0.9, 0), (50, 50, 10, 10, 0, 0.8, 1)]),
    )
    found = YoloDetector("fake-obb.pt", device="cpu").detect(PICTURE, ["plane"], 0.2)

    [plane] = from_objects(found, AnnotationKind.OBBOX)
    assert plane.label == "plane", "only the project's classes"
    assert plane.kind is AnnotationKind.OBBOX
    assert plane.rotation == pytest.approx(30.0, abs=1e-3)
    assert plane.box.xywh == pytest.approx((80.0, 70.0, 40.0, 20.0))


def test_an_oriented_model_gives_a_box_project_the_enclosing_box(weight) -> None:
    weight(_oriented([(100, 80, 40, 20, math.radians(90), 0.9, 0)]))
    found = YoloDetector("fake-obb.pt", device="cpu").detect(PICTURE, ["plane"], 0.2)

    [plane] = from_objects(found, AnnotationKind.RECT)
    assert plane.rotation == 0
    # Turned a quarter, the 40x20 box stands 20 wide and 40 tall.
    assert plane.box.xyxy == pytest.approx((90.0, 60.0, 110.0, 100.0), abs=1e-3)


def test_a_segmentation_model_gives_the_mask_and_the_box_around_it(weight) -> None:
    masks = torch.zeros(3, 160, 200)
    masks[0, 10:30, 20:60] = 1
    masks[1, 50:60, 50:60] = 1
    boxes = torch.tensor([[19, 9, 61, 31, 0.9, 0], [50, 50, 60, 60, 0.8, 1], [100.0, 100, 120, 120, 0.7, 0]])
    weight(_Ultralytics("segment", {0: "car", 1: "tree"}, boxes=boxes, masks=masks))
    detector = YoloDetector("fake-seg.pt", device="cpu")
    first, empty = detector.detect(PICTURE, ["car"], 0.2)

    assert detector.draws_masks
    assert first.box.xyxy == (20, 10, 60, 30) and first.mask.sum() == 800
    # A mask of nothing leaves the box the model gave.
    assert empty.box.xyxy == (100, 100, 120, 120)
    assert [a.label for a in from_objects([first, empty], AnnotationKind.POLYGON)] == ["car"]


def test_a_pose_model_gives_joints_as_sure_as_it_is(weight) -> None:
    joints = torch.tensor([[[30.0, 30, 0.9], [40, 40, 0.3], [0, 0, 0.01]]])
    boxes = torch.tensor([[20.0, 20, 60, 60, 0.9, 0]])
    weight(_Ultralytics("pose", {0: "person"}, boxes=boxes, keypoints=joints))
    found = YoloDetector("fake-pose.pt", device="cpu").detect(PICTURE, ["person"], 0.2)

    [pose] = from_objects(found, AnnotationKind.KEYPOINTS)
    assert [seen for *_, seen in points_of(pose)] == [2, 1, 0]


def test_a_depth_head_is_shown_the_colours_as_they_are(weight) -> None:
    """Ultralytics takes an array for BGR, so an RGB one reached the model with red and blue swapped."""
    metres = torch.full((160, 200), 4.0)
    model = weight(_Ultralytics("depth", {}, depth=metres))
    red = np.zeros((160, 200, 3), np.uint8)
    red[..., 0] = 255
    found = YoloDepth("yolo26n-depth.pt", device="cpu").estimate(red)
    assert found.data.shape == (160, 200) and found.range == (4.0, 4.0)
    assert isinstance(model.asked["source"], Image.Image)
    assert model.asked["source"].getpixel((0, 0)) == (255, 0, 0)


def test_a_model_runs_where_it_is_told(weight) -> None:
    """Ultralytics picks a device of its own when none is given: the CPU, on a Mac."""
    model = weight(_oriented([(100, 80, 40, 20, 0.0, 0.9, 0)]))
    YoloDetector("fake-obb.pt", device="cpu").detect(PICTURE, ["plane"], 0.0)
    assert model.asked["device"] == "cpu" and model.asked["conf"] == 0.0
    assert model.asked["retina_masks"] is True, "else outlines come from a coarse mask"


@pytest.mark.parametrize("task", ["semantic", "depth"])
def test_a_model_that_values_every_pixel_runs_on_the_device_it_was_given(weight, task) -> None:
    values = {"semantic_mask" if task == "semantic" else "depth": torch.zeros((160, 200))}
    model = weight(_Ultralytics(task, {0: "road"}, **values))
    Yolo("fake.pt", device="cpu").dense(PICTURE)
    assert model.asked["device"] == "cpu"


def test_a_weight_for_another_task_is_refused_when_it_loads(weight) -> None:
    weight(_Ultralytics("detect", {0: "car"}))
    for load in (YoloDepth, YoloSemantic):
        with pytest.raises(ValidationFailed, match="for another task"):
            load("/srv/w/yolo26n.pt", device="cpu")


def test_the_task_of_a_weight_is_looked_up_once(tmp_path, monkeypatch) -> None:
    loads: list[str] = []
    path = tmp_path / "scene.pt"
    path.write_bytes(b"one")

    def load(name: str) -> _Ultralytics:
        loads.append(name)
        return _Ultralytics("semantic", {0: "road"})

    monkeypatch.setattr("ultralytics.models.YOLO", load)
    assert semantic.is_semantic(str(path)) and semantic.is_semantic(str(path))
    assert len(loads) == 1
    written = path.stat()
    path.write_bytes(b"another")
    os.utime(path, ns=(written.st_atime_ns, written.st_mtime_ns))  # within one tick of the disk's clock
    assert semantic.is_semantic(str(path)) and len(loads) == 2


@pytest.mark.parametrize("task", ["classify", "semantic", "depth"])
def test_a_model_that_finds_no_objects_is_refused_at_once(weight, task: str) -> None:
    weight(_Ultralytics(task, {0: "car"}))
    with pytest.raises(ValidationFailed, match="finds no objects"):
        YoloDetector("fake.pt", device="cpu")


def test_every_preset_task_can_be_pre_annotated() -> None:
    """A type missing here failed the whole job with a bare KeyError.

    3D scenes have no image for a model to look at, and text is read by an OCR engine.
    """
    for preset in SetupType:
        kind = get_type(preset.preset_type) if preset.preset_type else None
        if kind is not None and not preset.is_scene and kind.key != "text_region":
            assert choose(PreannotateRequest(mode="zero-shot"), kind).weights
    with pytest.raises(ValidationFailed, match="only fills a classification task"):
        choose(PreannotateRequest(mode="clip"), get_type("box"))


def test_a_3d_project_gets_a_box_lifted_from_each_mask(monkeypatch, tmp_path) -> None:
    def fake_lift(repo, path, mask, *, device):
        if mask.sum() < 10:
            raise InferenceFailed("The depth map has no estimate on that object")
        return Box3D(cx=0.0, cy=0.0, cz=6.0, length=1.0, width=0.5, height=float(mask.sum()) / 100, yaw=0.0)

    monkeypatch.setattr(running, "lift_object", fake_lift)
    person, small, nothing = np.zeros((3, 20, 20), dtype=bool)
    person[0:10, 0:18] = True
    small[0:2, 0:2] = True  # too small to have depth: dropped, not fatal
    lift = running._lifting(None, "auto")

    box = lift("scene.png", seen("person", 0.9, mask=person))
    assert (box.kind, box.label, box.confidence) == (AnnotationKind.BOX3D, "person", 0.9)
    assert box.box3d.height == pytest.approx(1.8)
    assert lift("scene.png", seen("bicycle", 0.8, mask=small)) is None
    assert lift("scene.png", seen("person", 0.7, mask=nothing)) is None


def test_open_vocabulary_prompt_keeps_the_encoder_out_of_the_working_directory(tmp_path, monkeypatch, weight):
    """Ultralytics would download the text encoder into whatever directory the
    server started in, and warns about torch.jit while loading it."""
    import warnings

    import ultralytics.utils
    import ultralytics.utils.downloads
    from ultralytics.nn.tasks import YOLOEModel

    fetched: list[str] = []
    monkeypatch.setitem(ultralytics.utils.SETTINGS, "weights_dir", str(tmp_path / "weights"))

    def download(path) -> str:
        fetched.append(str(path))
        path.parent.mkdir(parents=True)
        path.write_bytes(b"encoder")
        return str(path)

    monkeypatch.setattr(ultralytics.utils.downloads, "attempt_download_asset", download)

    def set_classes(labels: list[str]) -> None:
        warnings.warn(
            "`torch.jit.load` is deprecated. Please switch to `torch.export`.", FutureWarning, stacklevel=1
        )
        prompted.extend(labels)

    prompted: list[str] = []
    network = YOLOEModel.__new__(YOLOEModel)
    network.__dict__["yaml"] = {"text_model": "mobileclip2:b"}
    model = _Ultralytics("segment", {0: "forklift"})
    model.model, model.set_classes = network, set_classes
    detector = Yolo(weight(model) and "yoloe-26s-seg.pt", device="cpu")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        detector.objects(PICTURE, lambda names: {}, prompt=["forklift"])
    assert prompted == ["forklift"]
    assert fetched == [str(tmp_path / "weights" / "mobileclip2_b.ts")]
