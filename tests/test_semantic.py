"""Semantic Segmentation projects: label maps as RLE masks, label PNGs, model output,
pre-annotation and the agent.

Every image and label map is drawn here: a 40x30 picture with a "sky" band.
"""

from __future__ import annotations

import io
from dataclasses import replace

import numpy as np
import pytest
import semantic_fixtures
from fake_models import FakeDetector, detect_with, seen
from PIL import Image
from semantic_fixtures import CLASSES, HEIGHT, WIDTH, _label_map, _picture, _png, _put_mask

from visiofirm.domain import Annotation, AnnotationKind, BBox, Mask
from visiofirm.errors import ValidationFailed
from visiofirm.services import semantic

client = semantic_fixtures.client
project = semantic_fixtures.project


# ------------------------------------------------------------------ masks
@pytest.mark.parametrize("seed", range(20))
def test_rle_round_trips_any_shape(seed) -> None:
    rng = np.random.default_rng(seed)
    height, width = rng.integers(1, 25, 2)
    pixels = rng.random((height, width)) < rng.random()
    mask = semantic.encode(pixels)
    assert np.array_equal(semantic.decode(mask), pixels)
    assert mask.area == int(pixels.sum()) and sum(mask.counts) == height * width


def test_rle_is_coco_column_major_and_starts_unlabelled() -> None:
    pixels = np.array([[1, 0], [1, 1]], dtype=bool)
    # Columns first: (1, 1) then (0, 1); a leading 0 says the first run is labelled.
    assert semantic.encode(pixels).as_values() == {"size": [2, 2], "counts": [0, 2, 1, 1]}


def test_a_mask_whose_runs_miss_pixels_is_refused() -> None:
    with pytest.raises(ValidationFailed):
        Mask(2, 2, (1, 2))
    with pytest.raises(ValidationFailed):
        Annotation(label="sky", kind=AnnotationKind.MASK, box=BBox(0, 0, 1, 1))


def test_overlapping_masks_settle_to_the_first_and_predictions_fill_only_gaps() -> None:
    top = np.zeros((HEIGHT, WIDTH), dtype=bool)
    top[:15] = True
    everything = np.ones((HEIGHT, WIDTH), dtype=bool)
    sky = Annotation(
        label="sky", kind=AnnotationKind.MASK, box=BBox(0, 0, WIDTH, 15), mask=semantic.encode(top)
    )
    road = replace(sky, label="road", mask=semantic.encode(everything))
    guess = replace(sky, label="car", mask=semantic.encode(everything), confidence=0.9)
    label_map, labels = semantic.compose([sky, road, guess], HEIGHT, WIDTH)
    assert labels[:2] == ["sky", "road"] and (label_map[:15] == 1).all() and (label_map[15:] == 2).all()
    settled = semantic.disjoint([sky, road, guess], HEIGHT, WIDTH)
    assert semantic.coverage(settled) == {"sky": 15 * WIDTH, "road": 15 * WIDTH}
    assert settled[-1] is guess


def test_a_mask_of_another_size_is_refused() -> None:
    small = semantic.encode(np.ones((2, 2), dtype=bool))
    item = Annotation(label="sky", kind=AnnotationKind.MASK, box=BBox(0, 0, 2, 2), mask=small)
    with pytest.raises(ValidationFailed):
        semantic.disjoint([item], HEIGHT, WIDTH)


# ------------------------------------------------------------------ label PNGs
@pytest.mark.parametrize("mode", ["P", "L"])
def test_label_pngs_round_trip(mode) -> None:
    masks = semantic.from_png(_png(_label_map(), mode), CLASSES, HEIGHT, WIDTH)
    assert [m.label for m in masks] == ["sky", "road"]
    assert masks[0].box == BBox(0, 0, WIDTH, 10)
    written = Image.open(io.BytesIO(semantic.to_png(masks, CLASSES, HEIGHT, WIDTH)))
    assert written.mode == "P" and np.array_equal(np.asarray(written), _label_map())
    # Pascal VOC's palette: index 1 is dark red.
    assert written.getpalette()[3:6] == [128, 0, 0]


def test_void_is_unlabelled_and_unknown_indices_are_refused() -> None:
    label_map = _label_map()
    label_map[10:20] = semantic.VOID
    assert semantic.coverage(semantic.from_png(_png(label_map, "P"), CLASSES, HEIGHT, WIDTH)) == {
        "sky": 10 * WIDTH,
        "road": 10 * WIDTH,
    }
    label_map[0, 0] = 9
    with pytest.raises(ValidationFailed):
        semantic.from_png(_png(label_map, "P"), CLASSES, HEIGHT, WIDTH)
    with pytest.raises(ValidationFailed):
        semantic.from_png(_png(np.zeros((HEIGHT, WIDTH, 3), np.uint8), "RGB"), CLASSES, HEIGHT, WIDTH)
    with pytest.raises(ValidationFailed):
        semantic.from_png(_png(_label_map()[:5], "P"), CLASSES, HEIGHT, WIDTH)


# ------------------------------------------------------------------ model output
def test_instances_paint_the_surer_object_on_top() -> None:
    left = np.zeros((HEIGHT, WIDTH), dtype=bool)
    left[:, :25] = True
    right = np.zeros((HEIGHT, WIDTH), dtype=bool)
    right[:, 15:] = True
    found = semantic.from_instances([left, right, right], ["car", "road", "road"], [0.4, 0.8, 0.6])
    by_label = {a.label: a for a in found}
    assert by_label["road"].mask.area == 25 * HEIGHT and by_label["road"].confidence == 0.8
    assert by_label["car"].mask.area == 15 * HEIGHT and all(a.is_prediction for a in found)


def test_a_semantic_models_classes_are_named_as_the_project_names_them() -> None:
    from visiofirm.inference.semantic import ClassMap
    from visiofirm.services.preannotate.prompting import prompting
    from visiofirm.services.preannotate.results import from_class_map

    class_map = np.asarray(_label_map(), dtype=np.int32)
    names = {0: "wall", 1: "sky", 2: "road;route"}
    found = from_class_map(
        ClassMap(class_map, names, {0: 0.5, 1: 0.9, 2: 0.7}),
        prompting(CLASSES, prompt_map={"road": "route"}),
    )
    assert {a.label: a.confidence for a in found} == {"sky": 0.9, "road": 0.7}


def test_the_catalogue_offers_semantic_weights_only_for_semantic_projects() -> None:
    from visiofirm.inference.registry import ultralytics_installed
    from visiofirm.inference.weights import catalogue

    if not ultralytics_installed():
        pytest.skip("needs the ultralytics extra")
    semantic_weights = catalogue("semantic")
    assert semantic_weights and all("-sem" in name for name in semantic_weights)
    assert not any("-sem" in name for name in catalogue("detect") + catalogue("segment"))


# ------------------------------------------------------------------ pre-annotation
def _repo(name: str):
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository

    return ProjectRepository.open(project_root(name))


def _run(repo, request):
    from visiofirm.services.jobs import Job, JobHandle
    from visiofirm.services.preannotate.running import run_preannotation

    return run_preannotation(repo, request, JobHandle(Job(id="t", kind="t", key="t")))


def test_an_instance_models_masks_become_label_map_predictions(client, monkeypatch) -> None:
    from visiofirm.schemas import PreannotateRequest

    client.post(
        "/projects", json={"name": "Painted", "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    client.post("/projects/Painted/images", files=[("files", ("a.png", _picture(), "image/png"))])

    detect_with(
        monkeypatch,
        seen("sky", 0.9, (0, 0, WIDTH, 10), _label_map() == 1),
        seen("road", 0.6, (0, 20, WIDTH, HEIGHT), _label_map() == 2),
    )
    result = _run(_repo("Painted"), PreannotateRequest(mode="zero-shot", model="tiny"))
    assert result["processed"] == 1 and result["predictions"] == 2
    found = client.get("/projects/Painted/images/a.png/annotations").json()["predictions"]
    assert {a["label"]: a["confidence"] for a in found} == {"sky": 0.9, "road": 0.6}
    assert all(a["type"] == "mask" for a in found)

    # Accepted like any prediction: the masks become the image's annotations.
    accepted = client.post("/projects/Painted/predictions/accept", json={})
    assert accepted.status_code == 200, accepted.text
    png = client.get("/projects/Painted/images/a.png/mask").content
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(png))), _label_map())


def test_a_semantic_model_runs_instead_of_the_detector(client, monkeypatch) -> None:
    from visiofirm.inference.semantic import ClassMap
    from visiofirm.schemas import PreannotateRequest

    client.post(
        "/projects", json={"name": "Scened", "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    client.post("/projects/Scened/images", files=[("files", ("a.png", _picture(), "image/png"))])

    class Model:
        def close(self) -> None: ...

        def predict(self, image: Image.Image) -> ClassMap:
            assert image.size == (WIDTH, HEIGHT)
            return ClassMap(_label_map().astype(np.int32), {0: "wall", 1: "sky", 2: "road"}, {1: 0.8, 2: 0.7})

    monkeypatch.setattr("visiofirm.inference.semantic.load_semantic", lambda model, *, device: Model())
    result = _run(_repo("Scened"), PreannotateRequest(mode="custom-model", model="segformer-b0-ade"))
    assert result["predictions"] == 2
    found = client.get("/projects/Scened/images/a.png/annotations").json()["predictions"]
    assert {a["label"] for a in found} == {"sky", "road"}
    assert all(a["origin"] == "model:segformer-b0-ade" for a in found)


# ------------------------------------------------------------------ the agent
def test_the_agent_reads_coverage_and_paints_with_one_click(client, project, monkeypatch) -> None:
    from visiofirm.services.click_segment import SEGMENTER, ClickResult

    _put_mask(client, project, "a.png", _png(_label_map(), "P"))

    def call(tool: str, **arguments):
        out = client.post(
            f"/agent/tools/{tool}", json={"arguments": {"project": project, **arguments}}
        ).json()
        assert not out["isError"], (tool, out["content"][0]["text"])
        return out["structuredContent"]

    read = call("get_annotations", image="a.png")
    assert read["labelled_fraction"] == pytest.approx(20 / 30, abs=1e-3)
    assert {a["label"]: a["pixels"] for a in read["annotations"]} == {"sky": 10 * WIDTH, "road": 10 * WIDTH}

    car = np.zeros((HEIGHT, WIDTH), dtype=bool)
    car[12:18, 5:15] = True
    monkeypatch.setattr(SEGMENTER, "click", lambda *args, **kwargs: ClickResult(car, 0.95, "stub"))
    painted = call("segment", image="a.png", points=[[10, 15]], save_as_prediction="car")
    assert (
        painted["pixels"] == 60 and painted["bbox"] == [5, 12, 10, 6] and painted["saved_as_prediction"] == 1
    )
    proposals = client.get(f"/projects/{project}/images/a.png/annotations").json()["predictions"]
    assert any(a["label"] == "car" and a["type"] == "mask" for a in proposals)
    view = client.post(
        "/agent/tools/view_image", json={"arguments": {"project": project, "image": "a.png"}}
    ).json()
    assert not view["isError"] and view["content"][1]["mimeType"] == "image/jpeg"


def test_running_out_of_gpu_memory_stops_the_run_to_resume_on_cpu(client, monkeypatch) -> None:
    from visiofirm.errors import OutOfGpuMemory
    from visiofirm.inference.failures import running
    from visiofirm.schemas import PreannotateRequest

    client.post(
        "/projects", json={"name": "Squeezed", "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    pictures = [("files", (name, _picture(), "image/png")) for name in ("a.png", "b.png")]
    client.post("/projects/Squeezed/images", files=pictures)

    class OutOfMemoryError(RuntimeError):
        pass

    class Detector(FakeDetector):
        def detect(self, *asked):
            if full:
                with running("the detector"):
                    raise OutOfMemoryError("CUDA out of memory. Tried to allocate 2.00 GiB")
            return super().detect(*asked)

    sky = seen("sky", 0.9, (0, 0, WIDTH, 10), _label_map() == 1)
    detect_with(monkeypatch, load=lambda name, *, device: Detector(sky))
    full = True
    # Not one image skipped after another: the run ends, for the job to say why.
    with pytest.raises(OutOfGpuMemory):
        _run(_repo("Squeezed"), PreannotateRequest(mode="zero-shot", model="tiny", device="cuda"))
    # Resumed on the CPU, it does the images still pending.
    full = False
    result = _run(_repo("Squeezed"), PreannotateRequest(mode="zero-shot", model="tiny", device="cpu"))
    assert result["processed"] == 2 and result["skipped"] == 0
