"""Models that cannot load, cannot run or do not fit: what is said, what goes on, and what stays in memory."""

from __future__ import annotations

import gc
import subprocess
import sys
import threading
import time
import uuid
import weakref
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest
from conftest import ensure_organisation
from fake_models import FakeDetector, FakeReader, detect_with, read_with, seen
from PIL import Image
from test_click_segment import FakeModel

from visiofirm.annotypes import get_type
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import InferenceFailed, ModelUnavailable, NotInstalled, OutOfGpuMemory, ValidationFailed
from visiofirm.inference import depth, detection, segmentation
from visiofirm.inference.depth import DepthMap
from visiofirm.inference.failures import loading, running
from visiofirm.inference.loaded import Shared
from visiofirm.inference.ocr.reading import TextBox
from visiofirm.inference.registry import ULTRALYTICS_HINT
from visiofirm.preannotator import VFPreAnnotator
from visiofirm.schemas.ocr import OcrRequest
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services import ocr
from visiofirm.services.click_segment import ClickSegmenter
from visiofirm.services.depth import maps
from visiofirm.services.detect import detect
from visiofirm.services.jobs import Job, JobHandle, JobState
from visiofirm.services.local_jobs import InProcessJobs
from visiofirm.services.preannotate.prompting import prompting
from visiofirm.services.preannotate.running import run_preannotation, start_preannotation

PICTURES = ("a.png", "b.png", "c.png")


def _project(folder: Path, kind: SetupType = SetupType.BOUNDING_BOX) -> ProjectRepository:
    name = f"Fails-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(folder / name, name=name, setup_type=kind, org_id=ensure_organisation())
    repo.classes.add(["car", "traffic light, red"])
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    for shade, picture in enumerate(PICTURES):
        Image.new("RGB", (64, 48), (shade, 0, 0)).save(repo.images_dir / picture)
    repo.images.add([(str(repo.images_dir / picture), 64, 48) for picture in PICTURES])
    return repo


def _run(repo: ProjectRepository, **request: object) -> dict[str, object]:
    asked = PreannotateRequest(**{"mode": "zero-shot", **request})
    return run_preannotation(repo, asked, JobHandle(Job("t", "preannotate", "t")))


def _finished(jobs: InProcessJobs, job_id: str) -> Job:
    deadline = time.monotonic() + 10
    while not (job := jobs.get(job_id)).state.is_final and time.monotonic() < deadline:
        time.sleep(0.02)
    return job


class OutOfMemoryError(RuntimeError):
    """As torch calls it for CUDA."""


FULL = {
    "cuda": OutOfMemoryError("CUDA out of memory. Tried to allocate 2.00 GiB"),
    "mps": RuntimeError("MPS backend out of memory (MPS allocated: 17.9 GB, max allowed: 18.1 GB)"),
}


class _Fails(FakeDetector):
    """Finds a car in the pictures before ``at``, and fails on the others up to ``until``."""

    def __init__(self, error: Exception, at: int = 0, until: int = 99) -> None:
        super().__init__(seen("car", 0.9))
        self.error, self.at, self.until, self.pictures = error, at, until, 0

    def detect(self, image: Image.Image, labels: Sequence[str], threshold: float):
        self.pictures += 1
        with running("the detector"):
            if self.at < self.pictures <= self.until:
                raise self.error
            return super().detect(image, labels, threshold)


# ------------------------------------------------------------------ a full graphics card
@pytest.mark.parametrize("card", FULL)
def test_a_full_card_ends_the_run_and_the_rest_waits_for_the_cpu(tmp_path, monkeypatch, card) -> None:
    repo = _project(tmp_path)
    detect_with(monkeypatch, load=lambda name, *, device: _Fails(FULL[card], at=1))
    jobs = InProcessJobs(max_workers=1)
    try:
        started = start_preannotation(jobs, repo, PreannotateRequest(mode="zero-shot"), 1)
        job = _finished(jobs, started.id)
    finally:
        jobs.shutdown()
    assert (job.state, job.error_code) == (JobState.FAILED, "cuda_oom")
    assert job.detail.startswith("The GPU ran out of memory with the detector.") and job.incident is None

    detect_with(monkeypatch, seen("car", 0.9))
    assert _run(repo, device="cpu")["processed"] == 2


@pytest.mark.parametrize("card", FULL)
def test_a_model_too_big_for_the_card_says_so(card) -> None:
    with pytest.raises(OutOfGpuMemory), loading("a model"):
        raise FULL[card]


def test_what_was_computed_goes_with_the_full_card() -> None:
    """The error is kept for the log; the tensors on its frames are not."""
    import gc
    import weakref

    class Tensor: ...

    kept: list[weakref.ref[Tensor]] = []

    def compute() -> None:
        tensor = Tensor()
        kept.append(weakref.ref(tensor))
        raise FULL["mps"]

    with pytest.raises(OutOfGpuMemory), running("a model"):
        compute()
    gc.collect()
    assert kept[0]() is None


# ------------------------------------------------------------------ nothing to run
def test_a_missing_package_is_named(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "transformers", None)
    monkeypatch.delitem(sys.modules, "visiofirm.inference.grounding_dino", raising=False)
    with pytest.raises(ModelUnavailable, match="transformers") as refused:
        detection.load_detector("tiny", device="cpu")
    assert "pip install" in str(refused.value.context["hint"])


@pytest.mark.parametrize("kind", [SetupType.SEGMENTATION, SetupType.BOUNDING_BOX_3D])
def test_missing_weights_end_the_run_instead_of_skipping_every_picture(tmp_path, monkeypatch, kind) -> None:
    def unavailable(name: str, *, device: str):
        with loading("SAM 2"):
            raise OSError("We couldn't connect to 'https://huggingface.co'")

    detect_with(monkeypatch, seen("car", 0.9))
    monkeypatch.setattr(segmentation, "load_segmenter", unavailable)
    repo = _project(tmp_path, kind)
    with pytest.raises(ModelUnavailable, match="Could not load SAM 2"):
        _run(repo)


def test_a_3d_run_without_its_depth_model_says_so(tmp_path, monkeypatch) -> None:
    from visiofirm.services.preannotate import running as run

    def lift(*_: object, **__: object):
        raise ModelUnavailable("Could not load moge-2-vits")

    mask = np.ones((48, 64), dtype=bool)
    detect_with(monkeypatch, seen("car", 0.9, mask=mask))
    monkeypatch.setattr(run, "lift_object", lift)
    with pytest.raises(ModelUnavailable, match="moge"):
        _run(_project(tmp_path, SetupType.BOUNDING_BOX_3D))


# ------------------------------------------------------------------ one bad picture
def test_a_picture_a_model_fails_on_is_skipped(tmp_path, monkeypatch) -> None:
    detect_with(monkeypatch, load=lambda name, *, device: _Fails(ValueError("odd shape"), at=1, until=2))
    done = _run(_project(tmp_path))
    assert (done["processed"], done["skipped_images"]) == (2, ["b.png"])


def test_a_broken_picture_is_skipped(tmp_path, monkeypatch) -> None:
    detect_with(monkeypatch, seen("car", 0.9))
    repo = _project(tmp_path)
    (repo.images_dir / "a.png").write_bytes(b"\x89PNG\r\n\x1a\nnot really")
    done = _run(repo)
    assert (done["processed"], done["skipped_images"]) == (2, ["a.png"])


def test_a_picture_an_ocr_engine_fails_on_is_skipped(tmp_path, monkeypatch) -> None:
    class Reader(FakeReader):
        def read(self, image: Image.Image, *, languages: Sequence[str], granularity: str) -> list[TextBox]:
            if image.getpixel((0, 0)) == (1, 0, 0):
                raise InferenceFailed("Tesseract refused this image")
            return [TextBox("EXIT", 0.9, (1.0, 2.0, 30.0, 10.0), ())]

    read_with(monkeypatch, Reader())
    done = _run(_project(tmp_path, SetupType.OCR), mode="ocr")
    assert (done["processed"], done["skipped_images"]) == (2, ["b.png"])


def test_a_broken_picture_is_refused_where_one_is_asked_for(tmp_path, monkeypatch) -> None:
    repo = _project(tmp_path, SetupType.OCR)
    broken = repo.images_dir / "a.png"
    broken.write_bytes(b"\x89PNG\r\n\x1a\nnot really")
    read_with(monkeypatch, FakeReader())
    with pytest.raises(ValidationFailed, match="cannot be read"):
        ocr.read_image(repo, repo.images.at(str(broken)), OcrRequest())

    with pytest.raises(ValidationFailed, match="cannot be read"):
        detect(str(broken), get_type("box"), prompting(["car"]), PreannotateRequest(mode="zero-shot"))
    with pytest.raises(ValidationFailed, match="cannot be read"):
        ClickSegmenter(loader=FakeModel).click(str(broken), "k", [(1.0, 1.0)], [1], None)


def test_a_full_card_ends_a_batch_of_depth_maps(tmp_path, monkeypatch) -> None:
    """One picture of three fails: skipped for its own sake, but not when the next would fail as well."""

    class Estimator:
        def __init__(self) -> None:
            self.error: Exception = ValueError("odd shape")
            self.closed = False

        def estimate(self, image: np.ndarray) -> DepthMap:
            with running("moge-2-vitl"):
                if image[0, 0, 0] == 1:
                    raise self.error
            return DepthMap(np.ones(image.shape[:2], np.float32), "moge-2-vitl")

        def close(self) -> None:
            self.closed = True

    model = Estimator()
    monkeypatch.setattr(depth, "load_depth", lambda name, *, device: model)
    repo = _project(tmp_path)

    def batch() -> Job:
        jobs = InProcessJobs(max_workers=1)
        try:
            started = maps.estimate_project(jobs, repo, model="moge-2-vitl", device="cpu", refresh=True)
            return _finished(jobs, started.id)
        finally:
            jobs.shutdown()

    done = batch()
    assert done.result == {
        "estimated": 2,
        "failed": 1,
        "failed_images": ["b.png"],
        "failed_reasons": {"moge-2-vitl failed on this picture: ValueError": 1},
    }
    assert done.detail == "1 of 3 images left out: moge-2-vitl failed on this picture: ValueError (1)"
    assert model.closed, "its memory is given back at the end"
    model.error = FULL["mps"]
    assert batch().error_code == "cuda_oom"


# ------------------------------------------------------------------ what is asked
def test_a_class_with_a_comma_stays_one_class(tmp_path, monkeypatch) -> None:
    asked: list[Sequence[str]] = []

    class Detector(FakeDetector):
        def detect(self, image: Image.Image, labels: Sequence[str], threshold: float):
            asked.append(labels)
            return []

    detect_with(monkeypatch, load=lambda name, *, device: Detector())
    _run(_project(tmp_path))
    assert list(asked[0]) == ["car", "traffic light, red"]


def test_a_run_stopped_by_its_owner_is_stopped_not_failed(tmp_path, monkeypatch) -> None:
    repo = _project(tmp_path)
    run = VFPreAnnotator(repo, "zero-shot")

    class Detector(FakeDetector):
        def detect(self, image: Image.Image, labels: Sequence[str], threshold: float):
            run.stop()
            return []

    detect_with(monkeypatch, load=lambda name, *, device: Detector())
    assert run.run()["status"] == "stopped"


# ------------------------------------------------------------------ memory
class _Model:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def test_two_runs_at_once_load_a_model_once() -> None:
    store: Shared[_Model] = Shared()
    loads: list[_Model] = []
    both = threading.Barrier(2, timeout=10)

    def load() -> _Model:
        time.sleep(0.05)
        loads.append(_Model())
        return loads[-1]

    def run() -> None:
        with store.borrow("yolo", load) as model:
            both.wait()
            assert not model.closed

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(loads) == 1 and loads[0].closed


def test_a_kept_model_goes_after_its_time_or_when_another_is_asked_for() -> None:
    store: Shared[_Model] = Shared()
    first, second = _Model(), _Model()
    with store.borrow("a", lambda: first, keep=60):
        pass
    assert not first.closed
    with store.borrow("a", _Model, keep=60) as again:
        assert again is first
    with store.borrow("b", lambda: second, keep=0.05):
        assert first.closed
    deadline = time.monotonic() + 5
    while not second.closed and time.monotonic() < deadline:
        time.sleep(0.01)
    assert second.closed


def test_a_model_that_did_not_load_is_tried_again() -> None:
    store: Shared[_Model] = Shared()

    def fails() -> _Model:
        raise ModelUnavailable("no network")

    with pytest.raises(ModelUnavailable), store.borrow("a", fails, keep=60):
        pass
    with store.borrow("a", _Model) as model:
        assert not model.closed


def test_a_run_gives_its_model_back(tmp_path, monkeypatch) -> None:
    closed: list[bool] = []

    class Detector(FakeDetector):
        def close(self) -> None:
            closed.append(True)

    detect_with(monkeypatch, load=lambda name, *, device: Detector(seen("car", 0.9)))
    _run(_project(tmp_path))
    assert closed == [True]


@pytest.mark.parametrize("video", [False, True])
def test_sam2_leaves_nothing_on_the_graphics_card(video: bool) -> None:
    """transformers keeps SAM 2's last position grid for good: 67 MB, which held 1.1 GB of a Mac's memory."""
    torch = pytest.importorskip("torch", reason="needs the inference extra")
    pytest.importorskip("transformers", reason="needs the inference extra")
    from transformers.models.sam2.modeling_sam2 import Sam2SinePositionEmbedding

    grids = [Sam2SinePositionEmbedding]
    if video:  # its model has both
        from transformers.models.sam2_video.modeling_sam2_video import Sam2VideoPositionEmbeddingSine

        from visiofirm.inference.tracking.sam2 import Sam2Video as Model

        grids.append(Sam2VideoPositionEmbeddingSine)
    else:
        from visiofirm.inference.sam2 import Sam2Segmenter as Model
    asked = torch.Size([1, 1, 32, 32]), "cpu", torch.float32, 8
    kept = [weakref.ref(grid.build_sine_position_embedding(*asked)) for grid in grids]
    assert all(grid() is not None for grid in kept)
    model = Model.__new__(Model)
    model._model = model._processor = None
    model.close()
    gc.collect()
    assert all(grid() is None for grid in kept)


def test_a_yolo_model_names_the_extra_that_brings_all_it_needs() -> None:
    """On an install without extras it named the one that has torch, and after that install the other."""
    code = """
import sys
sys.modules.update(torch=None, ultralytics=None)
from visiofirm.errors import ModelUnavailable
from visiofirm.inference import depth, detection, semantic
from visiofirm.services.tracking import running
loads = (detection.load_detector, semantic.load_semantic, depth.load_depth, running._load_pose)
for load, weight in zip(loads, ("yolo26n.pt", "yolo26n-sem.pt", "yolo26n-depth.pt", "yolo26n-pose.pt")):
    try:
        load(weight, device="cpu")
    except ModelUnavailable as exc:
        print(exc.context["hint"])
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.stdout.splitlines() == [ULTRALYTICS_HINT] * 4, done.stderr


def test_a_package_that_a_library_misses_is_named() -> None:
    """RapidOCR raises an error of its own for Arabic, without the name of the package."""
    with pytest.raises(NotInstalled, match="needs the package 'bidi'"), loading("RapidOCR"):
        try:
            raise ModuleNotFoundError("No module named 'bidi'", name="bidi")
        except ImportError as exc:
            raise ModuleNotFoundError("RTL recognition requires python-bidi") from exc


def test_the_package_that_arabic_needs_is_installed_with_the_reader() -> None:
    setup = (Path(__file__).parent.parent / "setup.py").read_text(encoding="utf-8")
    assert "python-bidi" in setup[setup.index("OCR_REQUIRES = [") :].split("]")[0]
