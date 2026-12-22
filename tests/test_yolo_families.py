"""Which published YOLO weights go where, and oriented-box models in pre-annotation."""

from __future__ import annotations

import math

import numpy as np
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("ultralytics", reason="YOLO needs the ultralytics extra")

from visiofirm.annotypes import get_type  # noqa: E402
from visiofirm.domain import AnnotationKind, SetupType  # noqa: E402
from visiofirm.utils import downloader  # noqa: E402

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
    monkeypatch.setattr(downloader, "known_models", lambda: set(PUBLISHED))


def test_every_yolo26_task_lands_in_its_own_list(published) -> None:
    # Open-vocabulary weights (YOLO-World, YOLOE) are offered only as such.
    assert set(downloader.catalogue("detect")) == {"yolo26n.pt", "yolo26n-objv1-150.pt"}
    assert set(downloader.catalogue("segment")) == {"yolo26n-seg.pt", "yolo26n-objv1-seg.pt"}
    assert set(downloader.catalogue("obb")) == {"yolo26n-obb.pt", "yolo26n-text.pt"}
    assert downloader.catalogue("classify") == ["yolo26n-cls.pt"]
    assert downloader.catalogue("pose") == ["yolo26n-pose.pt"]


def test_open_vocabulary_is_yoloe_and_world_but_not_the_text_region_detectors(published) -> None:
    assert set(downloader.catalogue("open_vocabulary")) == {
        "yoloe-26n-seg.pt",
        "yoloe-26n-seg-pf.pt",
        "yolov8s-worldv2.pt",
    }


def test_semantic_segmentation_heads_are_offered_nowhere(published) -> None:
    every = {
        n
        for task in ("detect", "segment", "obb", "classify", "pose", "open_vocabulary")
        for n in downloader.catalogue(task)
    }
    assert "yolo26n-sem-ade20k.pt" not in every


class _Obb:
    """What ultralytics returns for an oriented-box head: ``obb`` set, ``boxes`` None."""

    def __init__(self, rows):
        self.xywhr = torch.tensor([r[:5] for r in rows], dtype=torch.float32)
        self.conf = torch.tensor([r[5] for r in rows])
        self.cls = torch.tensor([r[6] for r in rows])
        corners = []
        for cx, cy, w, h, t, *_ in rows:
            corners.append(
                [
                    [cx + dx * math.cos(t) - dy * math.sin(t), cy + dx * math.sin(t) + dy * math.cos(t)]
                    for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))
                ]
            )
        self.xyxyxyxy = torch.tensor(corners, dtype=torch.float32)


class _Result:
    def __init__(self, rows):
        self.boxes = None
        self.masks = None
        self.obb = _Obb(rows)
        self.names = {0: "plane", 1: "ship"}


class _ObbModel:
    def __init__(self, rows):
        self.rows = rows

    def predict(self, *args, **kwargs):
        return [_Result(self.rows)]


def _processor(rows):
    from visiofirm.utils.VFPreAnnotator import ImageProcessor

    processor = ImageProcessor.__new__(ImageProcessor)
    processor.model_type = "yolo"
    processor.yolo_model = _ObbModel(rows)
    processor.yolo_model_path = "fake-obb.pt"
    processor.box_threshold = 0.2
    processor.text_threshold = 0.3
    processor.verbose = False
    processor._prompted = None
    processor._segmenter = None
    return processor


def test_an_oriented_model_keeps_its_angle_in_an_oriented_project() -> None:
    from PIL import Image

    from visiofirm.services.preannotate import to_annotations

    rows = [(100.0, 80.0, 40.0, 20.0, math.radians(30), 0.9, 0), (50.0, 50.0, 10.0, 10.0, 0.0, 0.8, 1)]
    out = _processor(rows).process_image(Image.new("RGB", (200, 160)), "plane", mode="OrientedBoundingBox")

    annotations = to_annotations(out, get_type("obb"))
    assert [a.label for a in annotations] == ["plane"], "only the project's classes"
    plane = annotations[0]
    assert plane.kind is AnnotationKind.OBBOX
    assert plane.rotation == pytest.approx(30.0, abs=1e-3)
    assert (plane.box.x, plane.box.y, plane.box.width, plane.box.height) == pytest.approx(
        (80.0, 70.0, 40.0, 20.0)
    )


def test_an_oriented_model_gives_a_box_project_the_enclosing_box() -> None:
    from PIL import Image

    rows = [(100.0, 80.0, 40.0, 20.0, math.radians(90), 0.9, 0)]
    out = _processor(rows).process_image(Image.new("RGB", (200, 160)), "plane", mode="BoundingBox")

    assert "rotations" not in out
    # Turned a quarter, the 40x20 box stands 20 wide and 40 tall.
    assert np.asarray(out["boxes"][0]) == pytest.approx([90.0, 60.0, 110.0, 100.0], abs=1e-3)


def test_every_preset_task_can_be_pre_annotated() -> None:
    """A type missing here failed the whole job with a bare KeyError.

    3D scenes have no image for a model to look at; run_preannotation refuses them.
    """
    from visiofirm.services.preannotate import processor_mode

    for preset in SetupType:
        if preset.preset_type and not preset.is_scene:
            assert processor_mode(get_type(preset.preset_type))
    assert processor_mode(get_type("obb")) == "OrientedBoundingBox"
    assert processor_mode(get_type("box3d")) == "Segmentation"


def test_a_3d_project_gets_a_box_lifted_from_each_mask(monkeypatch) -> None:
    import visiofirm.services.depth as depth_service
    from visiofirm.domain import Box3D
    from visiofirm.errors import InferenceFailed
    from visiofirm.services.preannotate import _to_box3d

    def fake_lift(repo, path, mask, *, model=None, device=None):
        if mask.sum() < 10:
            raise InferenceFailed("The depth map has no estimate on that object")
        return Box3D(cx=0.0, cy=0.0, cz=6.0, length=1.0, width=0.5, height=float(mask.sum()) / 100, yaw=0.0)

    monkeypatch.setattr(depth_service, "lift_object", fake_lift)
    masks = np.zeros((3, 20, 20), dtype=np.float32)
    masks[0, 0:10, 0:18] = 1  # a person
    masks[1, 0:2, 0:2] = 1  # too small to have depth: dropped, not fatal
    results = {"labels": ["person", "bicycle", "person"], "scores": [0.9, 0.8, 0.7], "masks": masks}

    found = _to_box3d(None, "scene.png", results, device="auto")

    assert [(a.kind, a.label, a.confidence) for a in found] == [(AnnotationKind.BOX3D, "person", 0.9)]
    assert found[0].box3d.height == pytest.approx(1.8)


def test_open_vocabulary_prompt_keeps_the_encoder_out_of_the_working_directory(tmp_path, monkeypatch):
    """Ultralytics would download the text encoder into whatever directory the
    server started in, and warns about torch.jit while loading it."""
    import warnings
    from types import SimpleNamespace

    import ultralytics.utils
    import ultralytics.utils.downloads

    from visiofirm.utils.VFPreAnnotator import ImageProcessor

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
    processor = ImageProcessor.__new__(ImageProcessor)
    processor._prompted = None
    processor.yolo_model_path = "yoloe-26s-seg.pt"
    processor.yolo_model = SimpleNamespace(
        model=SimpleNamespace(text_model="mobileclip2:b"), set_classes=set_classes
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        processor._prompt_open_vocabulary(["forklift"])
    assert prompted == ["forklift"]
    assert fetched == [str(tmp_path / "weights" / "mobileclip2_b.ts")]
