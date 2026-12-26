"""What a run says of a model that does not fit or fails, and how long models stay in memory."""

from __future__ import annotations

import errno
import pickle
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import ensure_organisation
from fake_models import FakeDetector, detect_with, seen
from PIL import Image

from visiofirm.annotypes import get_type
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import ModelUnavailable, ValidationFailed
from visiofirm.inference import depth, segmentation
from visiofirm.inference.depth import DepthMap
from visiofirm.inference.failures import loading, out_of_gpu_memory, running
from visiofirm.inference.loaded import Shared
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services import similarity
from visiofirm.services.depth import maps
from visiofirm.services.jobs import Job, JobHandle, JobState
from visiofirm.services.local_jobs import InProcessJobs
from visiofirm.services.preannotate import text
from visiofirm.services.preannotate.choosing import choose
from visiofirm.services.preannotate.running import Run, run_preannotation, start_preannotation


def _project(folder: Path, kind: SetupType = SetupType.BOUNDING_BOX, pictures: int = 3) -> ProjectRepository:
    name = f"Runs-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(folder / name, name=name, setup_type=kind, org_id=ensure_organisation())
    repo.classes.add(["car"])
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    for shade in range(pictures):
        path = repo.images_dir / f"{shade}.png"
        Image.new("RGB", (64, 48), (shade, 0, 0)).save(path)
        repo.images.add([(str(path), 64, 48)])
    return repo


def _finished(start: Callable[[InProcessJobs], Job]) -> Job:
    jobs = InProcessJobs(max_workers=1)
    try:
        job = start(jobs)
        deadline = time.monotonic() + 20
        while not job.state.is_final and time.monotonic() < deadline:
            time.sleep(0.02)
        return job
    finally:
        jobs.shutdown()


def _pre_annotated(repo: ProjectRepository, **request: object) -> Job:
    return _finished(lambda jobs: start_preannotation(jobs, repo, PreannotateRequest(**request), 1))


class _FailsFrom(FakeDetector):
    def __init__(self, error: Exception, at: int) -> None:
        super().__init__(seen("car", 0.9))
        self.error, self.at, self.pictures = error, at, 0

    def detect(self, image: Image.Image, labels: Sequence[str], threshold: float):
        self.pictures += 1
        with running("the detector"):
            if self.pictures > self.at:
                raise self.error
        return super().detect(image, labels, threshold)


# ------------------------------------------------------------------ a full graphics card
class AcceleratorError(RuntimeError):
    """As torch calls what a CUDA driver answers."""


@pytest.mark.parametrize(
    "error",
    [
        AcceleratorError("CUDA error: out of memory\nCUDA kernel errors might be asynchronously reported"),
        RuntimeError("CUDA error: out of memory"),
        RuntimeError("Invalid buffer size: 596.05 GiB"),
        RuntimeError("MPS backend out of memory (MPS allocated: 17.9 GB)"),
        RuntimeError("Insufficient Memory (00000008:kIOGPUCommandBufferCallbackErrorOutOfMemory)"),
        RuntimeError("cuDNN error: CUDNN_STATUS_ALLOC_FAILED"),
    ],
)
def test_every_way_a_card_says_that_it_is_full(tmp_path, monkeypatch, error) -> None:
    assert out_of_gpu_memory(error)
    detect_with(monkeypatch, load=lambda name, *, device: _FailsFrom(error, at=1))
    job = _pre_annotated(_project(tmp_path))
    assert (job.state, job.error_code, job.incident) == (JobState.FAILED, "cuda_oom", None)
    assert "the detector" in job.detail and "on the CPU" in job.detail


@pytest.mark.parametrize("error", [ValueError("out of memory"), RuntimeError("shapes differ"), MemoryError()])
def test_other_errors_are_no_full_card(error) -> None:
    assert not out_of_gpu_memory(error)


def test_a_run_stops_at_a_full_disk(tmp_path, monkeypatch) -> None:
    """The next picture's boxes would find no room either; the run is not told picture by picture."""
    full = OSError(errno.ENOSPC, "No space left on device", "/srv/secret-place")

    def store(self: object, *_found: object) -> None:
        raise full

    detect_with(monkeypatch, seen("car", 0.9))
    monkeypatch.setattr(Run, "_store", store)
    job = _pre_annotated(_project(tmp_path))
    assert (job.state, job.error_code) == (JobState.FAILED, "insufficient_storage")
    assert "disk space" in job.detail and "/srv" not in job.detail


# ------------------------------------------------------------------ pictures left out
def test_a_run_says_how_many_pictures_it_left_out_and_why(tmp_path, monkeypatch) -> None:
    repo = _project(tmp_path, pictures=4)
    (repo.images_dir / "0.png").write_bytes(b"\x89PNG\r\n\x1a\nnot really")
    detect_with(monkeypatch, load=lambda name, *, device: _FailsFrom(ValueError("/srv/x: odd shape"), at=1))
    job = _pre_annotated(repo)
    assert job.state is JobState.COMPLETED
    assert job.detail.startswith("3 of 4 images left out: the detector failed on this picture")
    assert "(2)" in job.detail and "This picture cannot be read (1)" in job.detail
    assert "/srv" not in job.detail
    assert job.result["skipped"] == 3 and sum(job.result["skipped_reasons"].values()) == 3


@pytest.mark.parametrize("kind", ["boxes", "text", "depth"])
def test_a_run_that_left_out_every_picture_has_failed(tmp_path, monkeypatch, estimators, kind) -> None:
    repo = _project(tmp_path, SetupType.OCR if kind == "text" else SetupType.BOUNDING_BOX, pictures=2)
    for picture in repo.images_dir.iterdir():
        picture.write_bytes(b"not a picture")
    detect_with(monkeypatch, seen("car", 0.9))
    monkeypatch.setattr(text, "borrow_engine", lambda name: nullcontext(SimpleNamespace(name="fake")))
    if kind == "depth":
        job = _finished(
            lambda jobs: maps.estimate_project(jobs, repo, model="moge-2-vits", device="cpu", refresh=True)
        )
    else:
        job = _pre_annotated(repo)
    assert (job.state, job.error_code, job.incident) == (JobState.FAILED, "all_left_out", None)
    assert job.detail.startswith("2 of 2 images left out: ") and job.detail.endswith("(2)")


@pytest.mark.parametrize("broken", [1, 2])
def test_a_similarity_index_says_what_it_left_out_and_fails_without_any(
    tmp_path, monkeypatch, broken
) -> None:
    repo = _project(tmp_path, pictures=2)
    for number in range(broken):
        (repo.images_dir / f"{number}.png").write_bytes(b"not a picture")
    vectors = SimpleNamespace(images=lambda pictures: np.ones((len(pictures), 4), dtype=np.float32))
    monkeypatch.setattr(similarity, "embedder", lambda: vectors)
    job = _finished(lambda jobs: similarity.index_project(jobs, repo))
    assert job.detail == f"{broken} of 2 images left out: This picture cannot be read ({broken})"
    if broken == 2:
        assert (job.state, job.error_code, job.incident) == (JobState.FAILED, "all_left_out", None)
    else:
        assert job.state is JobState.COMPLETED
        assert job.result == {"embedded": 1, "unreadable": 1, "unreadable_images": ["0.png"]}


def test_a_run_whose_model_failed_on_every_picture_names_its_incident(tmp_path, monkeypatch) -> None:
    detect_with(monkeypatch, load=lambda name, *, device: _FailsFrom(ValueError("odd shape"), at=0))
    job = _pre_annotated(_project(tmp_path))
    assert (job.state, job.error_code) == (JobState.FAILED, "all_left_out") and job.incident


def test_a_run_with_nothing_to_do_is_completed(tmp_path, monkeypatch, estimators) -> None:
    detect_with(monkeypatch, seen("car", 0.9))
    assert _pre_annotated(_project(tmp_path, pictures=0)).state is JobState.COMPLETED
    job = _finished(
        lambda jobs: maps.estimate_project(
            jobs, _project(tmp_path, pictures=0), model="moge-2-vits", device="cpu", refresh=True
        )
    )
    assert job.state is JobState.COMPLETED and not estimators


def test_a_run_that_left_out_nothing_says_nothing_of_it(tmp_path, monkeypatch) -> None:
    detect_with(monkeypatch, seen("car", 0.9))
    job = _pre_annotated(_project(tmp_path))
    assert job.detail == "3/3 images" and job.result["skipped_reasons"] == {}


def test_what_failed_unexpectedly_on_a_picture_is_an_incident(tmp_path, monkeypatch) -> None:
    from visiofirm.services import job_running

    filed: list[Exception] = []
    monkeypatch.setattr(job_running, "file_incident", lambda job, exc: filed.append(exc) or "id")
    detect_with(monkeypatch, load=lambda name, *, device: _FailsFrom(ValueError("odd shape"), at=1))
    _pre_annotated(_project(tmp_path))
    assert [str(exc.__cause__) for exc in filed] == ["odd shape"], "once for each reason"


# ------------------------------------------------------------------ what the person reads
@pytest.mark.parametrize(
    ("error", "says"),
    [
        (OSError("We couldn't connect to 'https://huggingface.co'"), "could not be downloaded"),
        (pickle.UnpicklingError("/srv/weights/bad.pt: invalid load key"), "damaged"),
        (TypeError("/srv/weights/bad.pt is not a loadable checkpoint: truncated or corrupted"), "damaged"),
        (KeyError("/srv/odd"), "KeyError"),
    ],
)
def test_a_model_that_does_not_load_says_why_and_what_to_do(tmp_path, monkeypatch, error, says) -> None:
    def load(name: str, *, device: str):
        with loading("Grounding DINO base"):
            raise error

    detect_with(monkeypatch, load=load)
    job = _pre_annotated(_project(tmp_path), model="base")
    assert job.detail.startswith("Could not load Grounding DINO base") and says in job.detail
    assert "What helps: " in job.detail and "/srv" not in job.detail and job.incident


def test_the_models_are_named_as_people_know_them(monkeypatch) -> None:
    pytest.importorskip("transformers", reason="needs the inference extra")
    from visiofirm.inference import detection, grounding_dino

    def broken(*_: object, **__: object):
        raise OSError("We couldn't connect to 'https://huggingface.co'")

    monkeypatch.setattr(grounding_dino, "GroundingDino", broken)
    with pytest.raises(ModelUnavailable, match="Grounding DINO base"):
        detection.load_detector("base", device="cpu")


def test_a_damaged_weight_is_named_without_its_folder(tmp_path) -> None:
    pytest.importorskip("ultralytics", reason="needs the ultralytics extra")
    from visiofirm.inference.detection import load_detector

    (tmp_path / "bad.pt").write_bytes(b"nonsense" * 99)
    with pytest.raises(ModelUnavailable, match="bad.pt") as refused:
        load_detector(str(tmp_path / "bad.pt"), device="cpu")
    assert str(tmp_path) not in str(refused.value.as_payload()) and "damaged" in refused.value.detail


def test_a_missing_package_comes_with_its_command(tmp_path, monkeypatch) -> None:
    def load(name: str, *, device: str):
        with loading("Grounding DINO tiny"):
            raise ModuleNotFoundError("No module named 'transformers'", name="transformers")

    detect_with(monkeypatch, load=load)
    detail = _pre_annotated(_project(tmp_path)).detail
    assert "'transformers'" in detail and "pip install 'visiofirm[inference]'" in detail


def test_a_yolo_weight_without_its_package_comes_with_the_command(monkeypatch) -> None:
    from visiofirm.inference import weights
    from visiofirm.inference.semantic import is_semantic

    monkeypatch.setattr(weights, "ultralytics_installed", lambda: False)
    with pytest.raises(ModelUnavailable, match="Ultralytics") as refused:
        is_semantic("yolo26n-sem.pt")
    assert refused.value.context["hint"] == "pip install 'visiofirm[ultralytics]'"


def test_a_weight_that_nobody_publishes_is_named() -> None:
    from visiofirm.inference.weights import get_or_download_model

    with pytest.raises(ValidationFailed, match=r"yolo26z\.pt is no model"):
        get_or_download_model("yolo26z.pt")


# ------------------------------------------------------------------ a weight made for another task
def test_a_model_without_joints_is_refused_for_keypoints(tmp_path, monkeypatch) -> None:
    repo = _project(tmp_path)
    repo.for_task(repo.tasks.add("pose", "keypoints", "Pose")).classes.add(["car"])
    detect_with(monkeypatch, seen("car", 0.9))
    with pytest.raises(ValidationFailed, match=r"yolo26n\.pt finds no joints"):
        run_preannotation(
            repo,
            PreannotateRequest(mode="custom-model", model="/srv/w/yolo26n.pt", task="pose"),
            JobHandle(Job("t", "p", "t")),
        )


@pytest.mark.parametrize(
    "asked", [{"mode": "custom-model", "model": "yolo26n-cls.pt"}, {"model": "yolo26n.pt"}]
)
def test_a_weight_named_for_whole_pictures_is_refused_not_ignored(asked) -> None:
    with pytest.raises(ValidationFailed, match="CLIP"):
        choose(PreannotateRequest(**asked), get_type("classification"))
    assert choose(PreannotateRequest(), get_type("classification")).family == "clip"
    assert choose(PreannotateRequest(mode="clip", model="clip"), get_type("classification")).family == "clip"


def test_an_unknown_depth_model_is_refused_before_the_batch(tmp_path) -> None:
    jobs = InProcessJobs(max_workers=1)
    try:
        with pytest.raises(ValidationFailed, match="Unknown depth model"):
            maps.estimate_project(jobs, _project(tmp_path), model="moge-9", device="cpu", refresh=True)
    finally:
        jobs.shutdown()


# ------------------------------------------------------------------ models in memory
class _Model:
    closed = False

    def close(self) -> None:
        self.closed = True


def test_a_model_in_use_is_not_closed_when_another_is_asked_for() -> None:
    store: Shared[_Model] = Shared()
    with store.borrow("a", _Model) as first:
        with store.borrow("b", _Model) as second:
            assert not first.closed
        assert second.closed and not first.closed
        store.clear()
        assert not first.closed
    assert first.closed


def test_a_batch_of_depth_maps_drops_what_previews_kept(tmp_path, estimators) -> None:
    previews: Shared[_Model] = Shared()
    with previews.borrow("detector", _Model, keep=60) as kept:
        pass
    done = _finished(
        lambda jobs: maps.estimate_project(
            jobs, _project(tmp_path), model="moge-2-vits", device="cpu", refresh=True
        )
    )
    assert done.result["estimated"] == 3 and kept.closed


def test_a_run_that_loads_a_model_drops_what_previews_kept() -> None:
    previews: Shared[_Model] = Shared()
    runs: Shared[_Model] = Shared()
    with previews.borrow("moge", _Model, keep=60) as kept:
        pass
    assert not kept.closed
    with runs.borrow("detector", _Model):
        assert kept.closed


class _Estimator(_Model):
    def __init__(self, name: str) -> None:
        self.name = name

    def estimate(self, image: np.ndarray) -> DepthMap:
        time.sleep(0.02)
        return DepthMap(np.ones(image.shape[:2], np.float32), self.name)


@pytest.fixture
def estimators(monkeypatch: pytest.MonkeyPatch) -> list[_Estimator]:
    loaded: list[_Estimator] = []

    def load(name: str, *, device: str) -> _Estimator:
        loaded.append(_Estimator(name))
        return loaded[-1]

    monkeypatch.setattr(depth, "load_depth", load)
    return loaded


@pytest.mark.parametrize("models", [("moge-2-vits", "moge-2-vitl"), ("moge-2-vits", "moge-2-vits")])
def test_two_batches_of_depth_maps_load_each_model_once(tmp_path, estimators, models) -> None:
    """One of them asks for ``auto``, the other for the device that this stands for."""
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.inference.device import DevicePolicy

    jobs = InProcessJobs(max_workers=2)
    try:
        started = [
            maps.estimate_project(
                jobs, _project(tmp_path, pictures=8), model=model, device=where, refresh=True
            )
            for model, where in zip(models, ("auto", DevicePolicy.resolve("auto").device), strict=True)
        ]
        deadline = time.monotonic() + 20
        while not all(job.state.is_final for job in started) and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        jobs.shutdown()
    assert [job.result["estimated"] for job in started] == [8, 8]
    assert sorted(one.name for one in estimators) == sorted(set(models))
    assert all(one.closed for one in estimators)


def test_a_detector_is_one_for_auto_and_for_the_device_it_stands_for(tmp_path, monkeypatch) -> None:
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.inference.device import DevicePolicy

    loads: list[tuple[str, str]] = []
    both = threading.Barrier(2, timeout=10)

    class Detector(FakeDetector):
        def detect(self, image: Image.Image, labels: Sequence[str], threshold: float):
            both.wait()
            return []

    def load(name: str, *, device: str) -> Detector:
        loads.append((name, device))
        return Detector()

    detect_with(monkeypatch, load=load)
    monkeypatch.setattr(segmentation, "load_segmenter", lambda name, *, device: _Model())
    where = DevicePolicy.resolve("auto").device
    ended: list[object] = []

    def run(repo: ProjectRepository, device: str) -> None:
        asked = PreannotateRequest(device=device)
        ended.append(run_preannotation(repo, asked, JobHandle(Job("t", "p", "t")))["processed"])

    threads = [
        threading.Thread(target=run, args=(_project(tmp_path, pictures=1), device))
        for device in ("auto", where)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    assert ended == [1, 1] and loads == [("tiny", where)]


def test_a_3d_run_keeps_its_depth_model_to_its_end_and_no_longer(tmp_path, monkeypatch, estimators) -> None:
    """Also when another batch of depth maps runs between two of its pictures."""
    repo = _project(tmp_path, SetupType.BOUNDING_BOX_3D)
    other = _project(tmp_path, pictures=1)

    class Detector(FakeDetector):
        def detect(self, image: Image.Image, labels: Sequence[str], threshold: float):
            _finished(
                lambda jobs: maps.estimate_project(
                    jobs, other, model="moge-2-vits", device="cpu", refresh=True
                )
            )
            return super().detect(image, labels, threshold)

    mask = np.zeros((48, 64), dtype=bool)
    mask[10:40, 10:50] = True
    detect_with(monkeypatch, load=lambda name, *, device: Detector(seen("car", 0.9, mask=mask)))
    job = _pre_annotated(repo, device="cpu")
    assert job.state is JobState.COMPLETED, job.detail
    assert [one.name for one in estimators].count(depth.DEFAULT_MODEL) == 1
    assert all(one.closed for one in estimators)


def test_a_previews_model_is_kept_for_minutes_not_hours(monkeypatch, estimators) -> None:
    kept: list[float] = []

    class Timer(threading.Timer):
        def __init__(self, seconds: float, *more: object) -> None:
            kept.append(seconds)
            super().__init__(seconds, *more)

    monkeypatch.setattr(threading, "Timer", Timer)
    depth.estimate(np.zeros((8, 8, 3), np.uint8), device="cpu")
    assert len(kept) == 1 and 60 <= kept[0] <= 300


def test_a_weight_that_cannot_be_fetched_is_named(tmp_path, monkeypatch) -> None:
    pytest.importorskip("ultralytics", reason="needs the ultralytics extra")
    from visiofirm.inference import weights

    def refused(target: Path) -> str:
        raise OSError(f"No space left on device: {target}")

    def fetch(name: str) -> Path:
        return weights.fetch_asset(tmp_path / name)

    monkeypatch.setattr("ultralytics.utils.downloads.attempt_download_asset", refused)
    with pytest.raises(ModelUnavailable, match=r"yolo26n\.pt") as failed:
        weights.fetch_asset(tmp_path / "yolo26n.pt")
    assert str(tmp_path) not in str(failed.value.as_payload())
    tried: list[str] = []
    monkeypatch.setattr(depth, "load_depth", lambda name, *, device: tried.append(name) or fetch(name))
    job = _finished(
        lambda jobs: maps.estimate_project(
            jobs, _project(tmp_path), model="yolo26n-depth.pt", device="cpu", refresh=True
        )
    )
    assert (job.state, tried) == (JobState.FAILED, ["yolo26n-depth.pt"]), "not once for each picture"
    with pytest.raises(ValidationFailed, match=r"mine\.pt is not on this server"):
        weights.get_or_download_model(str(tmp_path / "mine.pt"))


def test_each_weight_has_an_origin_of_its_own() -> None:
    def origin(model: str) -> str:
        return choose(PreannotateRequest(mode="custom-model", model=model), get_type("box")).origin

    assert origin("yolo26n.pt") == "model:yolo26n.pt"
    first, second = origin("/runs/a/best.pt"), origin("/runs/b/best.pt")
    assert first != second and first.startswith("model:best.pt@") and "/" not in first
    assert len(origin("x" * 300 + ".pt")) <= 120
