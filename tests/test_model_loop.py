"""W9: prediction runs, evaluation metrics, uncertainty ordering, reveal setting,
run-aware prediction columns and run picking in Compare."""

from __future__ import annotations

import io
import json
import socket
import threading
import time
import uuid
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image


def _png(seed: int = 0, size: tuple[int, int] = (64, 48)) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"w9{uuid.uuid4().hex[:6]}"
    create_user("Model", "Loop", username, f"{username}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture(scope="module")
def live(cache_dir):
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"w9sdk{uuid.uuid4().hex[:6]}"
    create_user("Sdk", "Loop", username, f"{username}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield url, key
    server.should_exit = True
    thread.join(timeout=10)


def _unique(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:6]}"


def _project(
    client,
    prefix: str = "W9",
    *,
    setup: str = "Bounding Box",
    classes: tuple[str, ...] = ("car", "person"),
    images: int = 3,
    tasks: list[dict] | None = None,
) -> str:
    body: dict[str, Any] = {"name": _unique(prefix), "setup_type": setup, "classes": list(classes)}
    if tasks is not None:
        body["tasks"] = tasks
        body["classes"] = []
    made = client.post("/projects", json=body)
    assert made.status_code == 201, made.text
    folder = made.json()["name"]
    if images:
        files = [("files", (f"i{i}.png", _png(i), "image/png")) for i in range(images)]
        added = client.post(f"/projects/{folder}/images", files=files)
        assert added.status_code == 201, added.text
    return folder


def _predict(client, project: str, filename: str, predictions: list[dict], **extra: Any) -> None:
    response = client.put(
        f"/projects/{project}/images/{filename}/predictions",
        json={"predictions": predictions, **extra},
    )
    assert response.status_code == 200, response.text


def _annotate(client, project: str, filename: str, annotations: list[dict], **params: Any) -> None:
    response = client.put(
        f"/projects/{project}/images/{filename}/annotations",
        params=params or None,
        json={"annotations": annotations, "mark_reviewed": False},
    )
    assert response.status_code == 200, response.text


def _runs(client, project: str, **params: Any) -> list[dict]:
    response = client.get(f"/projects/{project}/runs", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _tool(client, name: str, /, **arguments: Any) -> dict:
    response = client.post(f"/agent/tools/{name}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()


def _wait_jobs(client, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not client.get("/jobs").json():
            return
        time.sleep(0.05)
    raise AssertionError("background job did not finish")


# ------------------------------------------------------------------ runs
def test_prediction_writes_get_runs_and_counts(client):
    project = _project(client, "Runs", images=3)
    _predict(
        client,
        project,
        "i0.png",
        [
            {"label": "car", "bbox": [0, 0, 20, 20], "confidence": 0.9},
            {"label": "person", "bbox": [30, 0, 20, 20], "confidence": 0.7},
        ],
    )
    runs = _runs(client, project)
    assert len(runs) == 1
    run = runs[0]
    assert run["kind"] == "manual" and run["model"] == "manual"
    assert (run["image_count"], run["prediction_count"]) == (1, 2)
    assert run["by_class"] == {"car": 1, "person": 1}
    assert run["parameters"] == {} and run["created_by"] is not None

    # A second image attached to the same run counts against it.
    _predict(
        client,
        project,
        "i1.png",
        [
            {"label": "car", "bbox": [0, 0, 20, 20], "confidence": 0.4},
        ],
        run_id=run["id"],
    )
    after = client.get(f"/projects/{project}/runs/{run['id']}").json()
    assert (after["image_count"], after["prediction_count"]) == (2, 3)
    assert after["by_class"] == {"car": 2, "person": 1}

    page = client.get(f"/projects/{project}/images/i1.png/annotations").json()
    assert page["predictions"][0]["run_id"] == run["id"]

    # An agent origin makes an agent run.
    _predict(
        client,
        project,
        "i2.png",
        [
            {"label": "car", "bbox": [0, 0, 20, 20], "confidence": 0.8},
        ],
        origin="agent:session-1",
    )
    kinds = {item["kind"] for item in _runs(client, project)}
    assert {"manual", "agent"} <= kinds
    agent = next(item for item in _runs(client, project) if item["kind"] == "agent")
    assert agent["origin"] == "agent:session-1"

    # Filtering runs, unknown run id and unknown kind.
    assert [item["id"] for item in _runs(client, project, kind="agent")] == [agent["id"]]
    missing = client.get(f"/projects/{project}/runs/missing")
    assert missing.status_code == 404
    bad = client.put(
        f"/projects/{project}/images/i0.png/predictions",
        json={"predictions": [{"label": "car", "bbox": [0, 0, 5, 5], "confidence": 0.5}], "run_id": "nope"},
    )
    assert bad.status_code == 404

    # A batch prediction write is one run.
    batch = client.post(
        f"/projects/{project}/annotations/batch",
        json={
            "predictions": {
                "i0.png": [{"label": "car", "bbox": [1, 1, 5, 5], "confidence": 0.5}],
                "i1.png": [{"label": "person", "bbox": [1, 1, 5, 5], "confidence": 0.5}],
            }
        },
    )
    assert batch.status_code == 200, batch.text
    newest = _runs(client, project)[0]
    assert (newest["image_count"], newest["prediction_count"], newest["parameters"].get("batch")) == (
        2,
        2,
        True,
    )

    # Accepting or discarding a run's predictions filters by run_id.
    accepted = client.post(
        f"/projects/{project}/predictions/accept",
        json={"min_confidence": 0.0, "run_id": run["id"], "dry_run": True},
    )
    assert accepted.status_code == 200, accepted.text
    discarded = client.delete(
        f"/projects/{project}/predictions", params={"run_id": agent["id"], "dry_run": True}
    )
    assert discarded.status_code == 200, discarded.text
    assert discarded.json()["would_delete"] == 1


def test_import_and_preannotation_runs(client, tmp_path, monkeypatch):
    from conftest import ensure_organisation

    from visiofirm.db.repository import ProjectRepository
    from visiofirm.domain import SetupType
    from visiofirm.services.importing import import_annotations

    # Import: human annotations carry an import run with counts.
    root = tmp_path / f"Imp-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        root, name="Import", setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    repo.add_classes(["car"])
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    image = repo.images_dir / "im0.png"
    Image.fromarray(np.zeros((120, 160, 3), dtype=np.uint8)).save(image)
    repo.add_images([(str(image.resolve()), 160, 120)])
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / "im0.txt").write_text("0 0.5 0.5 0.5 0.5\n", encoding="utf-8")
    assert import_annotations(repo, labels) == 1
    from visiofirm.services import runs

    listed = runs.list_runs(repo)
    assert len(listed) == 1
    run = listed[0]
    assert run.kind == "import" and run.model == "box"
    assert (run.image_count, run.prediction_count) == (1, 1)
    assert run.by_class["car"] == 1
    assert repo.annotations(repo.images()[0].image_id)[0].run_id == run.id

    # OCR pre-annotation: run kind "preannotate" with the engine and parameters.
    from visiofirm.inference.ocr import OcrEngine, TextBox
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services.jobs import Job, JobHandle
    from visiofirm.services.preannotate import run_preannotation

    class FakeOcr(OcrEngine):
        name = "rapidocr"

        def _read(self, image: Image.Image, *, languages: Any, granularity: str) -> list[TextBox]:
            width, height = image.size
            box = (1.0, 2.0, max(1.0, width - 2.0), max(1.0, height / 3))
            return [
                TextBox(
                    "FIRST",
                    0.95,
                    box,
                    (1.0, 2.0, width - 1, 2.0, width - 1, 2.0 + height / 3, 1.0, 2.0 + height / 3),
                )
            ]

    monkeypatch.setattr("visiofirm.services.ocr.load_engine", lambda name="auto": FakeOcr())
    ocr_project = _project(client, "OcrRun", setup="Text Recognition (OCR)", classes=(), images=2)

    from visiofirm.api.deps import project_root

    ocr_repo = ProjectRepository.open(project_root(ocr_project))
    result = run_preannotation(
        ocr_repo,
        PreannotateRequest(mode="ocr", engine="rapidocr", languages=["es"], granularity="line"),
        JobHandle(Job(id="t", kind="preannotate", key="t")),
    )
    assert result["predictions"] == 2
    ocr_runs = _runs(client, ocr_project)
    assert len(ocr_runs) == 1
    pre = ocr_runs[0]
    assert pre["kind"] == "preannotate" and pre["model"] == "rapidocr"
    assert pre["parameters"]["mode"] == "ocr" and pre["parameters"]["languages"] == ["es"]
    assert (pre["image_count"], pre["prediction_count"]) == (2, 2)
    page = client.get(f"/projects/{ocr_project}/images/i0.png/annotations").json()
    assert page["predictions"][0]["run_id"] == pre["id"]

    # Pose model choice is the YOLO-pose weight, recorded on the run (no default dependency).
    from visiofirm.annotypes import get_type
    from visiofirm.services.preannotate import processor_kwargs, run_model

    class Request:
        mode = "custom-model"
        model = "tiny"
        engine = "auto"

    assert processor_kwargs(Request(), get_type("keypoints")) == {
        "model_type": "yolo",
        "yolo_model_path": "yolo26n-pose.pt",
    }
    assert (
        run_model(Request(), get_type("keypoints"), processor_kwargs(Request(), get_type("keypoints")))
        == "yolo26n-pose.pt"
    )


def test_tracking_records_a_run(tmp_path):
    import cv2
    from conftest import ensure_organisation

    from visiofirm.db.repository import ProjectRepository
    from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
    from visiofirm.services import runs
    from visiofirm.tracker import TrackSettings, run_tracking

    repo = ProjectRepository.create(
        tmp_path / f"Track-{uuid.uuid4().hex[:8]}",
        name="Track",
        setup_type=SetupType.VIDEO_DETECTION,
        org_id=ensure_organisation(),
    )
    repo.add_classes(["car"])
    repo.videos_dir.mkdir(parents=True, exist_ok=True)
    path = repo.videos_dir / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for index in range(5):
        writer.write(np.full((48, 64, 3), 40 + index * 20, dtype=np.uint8))
    writer.release()
    video_id = repo.add_video(VideoRecord(0, str(path.resolve()), "clip.mp4", 0.5, 10.0, 5, 64, 48))
    repo.register_frames(video_id, target_fps=10.0)
    video = repo.require_video(video_id)
    keyframes = {
        0: [Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(2, 2, 10, 10))],
        4: [Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(20, 2, 10, 10))],
    }
    outcome = run_tracking(repo, video, keyframes, 4, TrackSettings(method="interpolate"))
    assert outcome.frames == 3 and outcome.stored == 3
    listed = runs.list_runs(repo)
    assert len(listed) == 1
    run = listed[0]
    assert (run.kind, run.model, run.origin) == ("track", "interpolate", "tracker:interpolate")
    assert (run.image_count, run.prediction_count) == (3, 3)
    rows = [a for group in repo.video_annotations(video_id).values() for a in group if a.is_prediction]
    assert len(rows) == 3 and all(row.run_id == run.id for row in rows)


def test_timeline_prediction_response_creates_and_evaluates_a_run(client, tmp_path):
    from hashlib import md5

    import cv2

    made = client.post("/projects", json={"name": _unique("TlRun"), "template": "count_video_events"})
    assert made.status_code == 201, made.text
    project = made.json()["name"]
    path = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for index in range(20):
        writer.write(np.full((48, 64, 3), 30 + index * 8, dtype=np.uint8))
    writer.release()
    data = path.read_bytes()
    upload_id = client.post("/uploads").json()["upload_id"]
    response = client.put(
        f"/uploads/{upload_id}/chunks",
        files={"chunk": ("clip.mp4", data)},
        data={"file_id": "v", "chunk_index": 0},
    )
    assert response.status_code == 200, response.text
    response = client.post(
        f"/uploads/{upload_id}/files",
        data={
            "file_id": "v",
            "filename": "clip.mp4",
            "total_chunks": 1,
            "checksum": md5(data).hexdigest(),
        },
    )
    assert response.status_code == 200, response.text
    imported = client.post(f"/projects/{project}/imports", json={"upload_id": upload_id, "target_fps": 10.0})
    assert imported.status_code == 200, imported.text
    video_id = client.get(f"/projects/{project}/videos").json()[0]["id"]
    event = {"label": "case_placed", "frame": 5, "values": {"size": "S", "hand": "left"}}
    saved = client.put(
        f"/projects/{project}/items/{video_id}/response",
        params={"draft": True},
        json={
            "values": {"pick_status": "P"},
            "events": [
                event,
                {
                    "label": "case_placed",
                    "frame": 10,
                    "values": {"size": "S", "hand": "left"},
                    "confidence": 0.9,
                },
            ],
        },
    )
    assert saved.status_code == 200, saved.text
    runs = _runs(client, project)
    assert len(runs) == 1
    run = runs[0]
    assert run["kind"] == "manual" and (run["image_count"], run["prediction_count"]) == (1, 1)
    assert run["by_class"] == {"case_placed": 1}
    timeline = client.get(f"/projects/{project}/items/{video_id}/response").json()["events"]
    assert sorted((item["frame"], item["run_id"] is not None) for item in timeline) == [
        (5, False),
        (10, True),
    ]
    evaluation = client.post(f"/projects/{project}/runs/{run['id']}/evaluate", json={})
    assert evaluation.status_code == 201, evaluation.text
    task = evaluation.json()["result"]["tasks"][0]
    assert task["task"] == "case_placed" and task["metric"] == "time"
    assert (task["ground_truth"], task["predictions"], task["matched"]) == (1, 1, 0)
    assert task["map50"] == 0.0
    assert (
        client.put(
            f"/projects/{project}/items/{video_id}/response",
            params={"draft": True},
            json={"values": {"pick_status": "P"}, "events": [event], "run_id": "missing"},
        ).status_code
        == 404
    )


# ------------------------------------------------------------------ evaluation
def test_box_evaluation_metrics_confusion_and_baseline(client):
    project = _project(client, "EvalBox", images=3)
    _annotate(
        client,
        project,
        "i0.png",
        [
            {"label": "car", "bbox": [0, 0, 100, 100]},
            {"label": "person", "bbox": [200, 0, 100, 100]},
        ],
    )
    _annotate(client, project, "i1.png", [{"label": "car", "bbox": [0, 0, 100, 100]}])
    _predict(
        client,
        project,
        "i0.png",
        [
            {"label": "car", "bbox": [0, 0, 100, 100], "confidence": 0.9},
            {"label": "person", "bbox": [200, 0, 100, 100], "confidence": 0.8},
            {"label": "person", "bbox": [400, 400, 50, 50], "confidence": 0.5},
        ],
    )
    run1 = _runs(client, project)[0]
    _predict(
        client,
        project,
        "i1.png",
        [
            {"label": "person", "bbox": [0, 0, 100, 100], "confidence": 0.7},
        ],
        run_id=run1["id"],
    )
    # A second run for the baseline: one true car on i0.
    _predict(
        client,
        project,
        "i0.png",
        [
            {"label": "car", "bbox": [0, 0, 100, 100], "confidence": 0.85},
        ],
        replace=False,
    )
    run2 = next(item for item in _runs(client, project) if item["id"] != run1["id"])

    made = client.post(
        f"/projects/{project}/runs/{run1['id']}/evaluate",
        json={"baseline_run_id": run2["id"]},
    )
    assert made.status_code == 201, made.text
    evaluation = made.json()
    assert evaluation["run_id"] == run1["id"] and evaluation["baseline_run_id"] == run2["id"]
    task = evaluation["result"]["tasks"][0]
    assert task["task"] == "box" and task["type"] == "box" and task["metric"] == "iou"
    assert (task["ground_truth"], task["predictions"], task["matched"]) == (3, 4, 2)
    assert task["precision"] == pytest.approx(0.5)
    assert task["recall"] == pytest.approx(2 / 3, abs=1e-4)
    assert task["f1"] == pytest.approx(4 / 7, abs=1e-4)
    assert task["map50"] == pytest.approx(0.75)
    assert task["map50_95"] == pytest.approx(0.75)
    classes = {item["label"]: item for item in task["classes"]}
    assert classes["car"] == {
        "label": "car",
        "ground_truth": 2,
        "predictions": 1,
        "tp": 1,
        "fp": 0,
        "fn": 1,
        "precision": 1.0,
        "recall": 0.5,
        "f1": 0.6667,
        "ap": 0.5,
        "ap50": 0.5,
    }
    assert classes["person"]["tp"] == 1 and classes["person"]["fp"] == 2
    assert classes["person"]["precision"] == pytest.approx(1 / 3, abs=1e-4)
    assert classes["person"]["recall"] == 1.0 and classes["person"]["ap"] == 1.0
    assert task["confusion"]["labels"] == ["car", "person", "background"]
    assert task["confusion"]["matrix"] == [[1, 1, 0], [0, 1, 0], [0, 1, 0]]
    items = {item["filename"]: item for item in task["items"]}
    assert "i2.png" not in items
    assert (items["i0.png"]["tp"], items["i0.png"]["fp"], items["i0.png"]["fn"]) == (2, 1, 0)
    assert (items["i1.png"]["tp"], items["i1.png"]["fp"], items["i1.png"]["fn"]) == (0, 1, 1)

    baseline = evaluation["baseline"]["tasks"][0]
    assert (baseline["ground_truth"], baseline["predictions"], baseline["matched"]) == (3, 1, 1)
    assert baseline["precision"] == 1.0 and baseline["recall"] == pytest.approx(1 / 3, abs=1e-4)
    assert baseline["map50"] == pytest.approx(0.25)
    baseline_classes = {item["label"]: item for item in baseline["classes"]}
    assert baseline_classes["person"]["ap"] == 0.0
    assert baseline_classes["person"]["precision"] is None

    # Stored and listed.
    stored = client.get(f"/projects/{project}/evaluations/{evaluation['id']}")
    assert stored.status_code == 200 and stored.json()["result"] == evaluation["result"]
    listed = client.get(f"/projects/{project}/evaluations", params={"run_id": run1["id"]}).json()
    assert [item["id"] for item in listed] == [evaluation["id"]]

    # Confidence floor drops low-confidence predictions everywhere.
    high = client.post(
        f"/projects/{project}/runs/{run1['id']}/evaluate",
        json={"confidence_threshold": 0.6},
    ).json()["result"]["tasks"][0]
    assert (high["ground_truth"], high["predictions"], high["matched"]) == (3, 3, 2)
    assert high["precision"] == pytest.approx(2 / 3, abs=1e-3)
    assert high["confusion"]["matrix"] == [[1, 1, 0], [0, 1, 0], [0, 0, 0]]

    # Same run as baseline, unknown task, unknown run and unknown evaluation.
    assert (
        client.post(
            f"/projects/{project}/runs/{run1['id']}/evaluate",
            json={"baseline_run_id": run1["id"]},
        ).status_code
        == 400
    )
    assert (
        client.post(f"/projects/{project}/runs/{run1['id']}/evaluate", json={"task": "nope"}).status_code
        == 400
    )
    assert client.post(f"/projects/{project}/runs/nope/evaluate", json={}).status_code == 404
    assert client.get(f"/projects/{project}/evaluations/999999").status_code == 404

    # Agent tools: list_runs / evaluate_run / list_evaluations / get_evaluation.
    tool_runs = _tool(client, "list_runs", project=project)
    assert len(tool_runs["structuredContent"]["runs"]) == 2
    tool_eval = _tool(client, "evaluate_run", project=project, run_id=run1["id"])
    assert tool_eval["structuredContent"]["evaluation"]["result"]["tasks"][0]["map50"] == pytest.approx(0.75)
    evaluation_id = tool_eval["structuredContent"]["evaluation"]["id"]
    assert (
        _tool(client, "get_evaluation", project=project, evaluation_id=evaluation_id)["structuredContent"][
            "evaluation"
        ]["id"]
        == evaluation_id
    )
    assert len(_tool(client, "list_evaluations", project=project)["structuredContent"]["evaluations"]) >= 2


def _evaluate(client, project: str, run_id: str, **body: Any) -> dict:
    made = client.post(f"/projects/{project}/runs/{run_id}/evaluate", json=body)
    assert made.status_code == 201, made.text
    return made.json()["result"]["tasks"][0]


def test_a_run_is_evaluated_on_the_images_people_approved(client):
    """Whatever people do with its predictions, a run is measured on what it wrote."""
    project = _project(client, "Approved", images=5)
    car, ghost = [10, 10, 100, 100], [300, 10, 40, 40]
    boxes = [
        {"label": "car", "bbox": car, "confidence": 0.9},
        {"label": "car", "bbox": ghost, "confidence": 0.6},
    ]
    _predict(client, project, "i0.png", boxes)
    run = _runs(client, project)[0]["id"]
    for name in ("i1.png", "i2.png", "i3.png", "i4.png"):
        _predict(client, project, name, boxes, run_id=run)
    images = f"/projects/{project}/images"

    # Nobody has looked at any image: there is nothing to measure against.
    untouched = _evaluate(client, project, run)
    assert (untouched["predictions"], untouched["items"], untouched["unannotated"]) == (0, [], 5)
    assert untouched["precision"] is None

    # i0: approved with the first box drawn again.
    approved = client.put(
        f"{images}/i0.png/annotations", json={"annotations": [{"label": "car", "bbox": car}]}
    )
    assert approved.status_code == 200, approved.text
    shown = client.get(f"{images}/i0.png/annotations").json()
    assert shown["predictions"] == [] and len(shown["annotations"]) == 1
    # i1: one prediction accepted, the other turned down.
    pending = client.get(f"{images}/i1.png/annotations").json()["predictions"]
    ids = {item["label"] + str(item["confidence"]): item["id"] for item in pending}
    for method, url, body in (
        ("POST", f"/projects/{project}/predictions/accept", {"annotation_ids": [ids["car0.9"]]}),
        ("POST", f"/projects/{project}/predictions/accept", {"images": ["i2.png"]}),
    ):
        done = client.request(method, url, json=body)
        assert done.status_code == 200, done.text
    turned_down = client.delete(f"/projects/{project}/predictions", params={"image": "i1.png"})
    assert turned_down.json()["deleted"] == 1, turned_down.text
    # i3: approved empty. i4: still pending.
    assert client.put(f"{images}/i3.png/annotations", json={"annotations": []}).status_code == 200

    task = _evaluate(client, project, run)
    assert {item["filename"]: (item["tp"], item["fp"], item["fn"]) for item in task["items"]} == {
        "i0.png": (1, 1, 0),
        "i1.png": (1, 1, 0),
        "i2.png": (2, 0, 0),
        "i3.png": (0, 2, 0),
    }
    assert (task["ground_truth"], task["predictions"], task["matched"], task["unannotated"]) == (4, 8, 4, 1)
    found = client.get(f"/projects/{project}/runs/{run}").json()
    assert (found["image_count"], found["prediction_count"]) == (5, 10)

    # Editing a proposal, then accepting it, does not flatter the model.
    edited = client.get(f"{images}/i4.png/annotations").json()["predictions"][1]["id"]
    assert client.patch(f"/projects/{project}/annotations/{edited}", json={"bbox": [0, 0, 9, 9]}).is_success
    assert client.post(f"/projects/{project}/predictions/accept", json={"images": ["i4.png"]}).is_success
    items = {item["filename"]: item for item in _evaluate(client, project, run)["items"]}
    assert (items["i4.png"]["tp"], items["i4.png"]["fp"], items["i4.png"]["fn"]) == (1, 1, 1)


def test_a_new_run_replaces_pending_predictions_and_not_decided_ones(client):
    project = _project(client, "Rerun", images=2)
    box = [{"label": "car", "bbox": [10, 10, 100, 100], "confidence": 0.9}]
    _predict(client, project, "i0.png", box)
    old = _runs(client, project)[0]["id"]
    _predict(client, project, "i1.png", box, run_id=old)
    done = client.put(
        f"/projects/{project}/images/i0.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [10, 10, 100, 100]}]},
    )
    assert done.status_code == 200, done.text
    _predict(client, project, "i0.png", [{"label": "person", "bbox": [10, 10, 100, 100], "confidence": 0.8}])
    new = _runs(client, project)[0]["id"]
    _predict(client, project, "i1.png", box, run_id=new)
    counts = {item["id"]: (item["image_count"], item["prediction_count"]) for item in _runs(client, project)}
    assert counts == {old: (1, 1), new: (2, 2)}
    # Both runs can be compared on the approved image.
    made = client.post(f"/projects/{project}/runs/{new}/evaluate", json={"baseline_run_id": old}).json()
    result, baseline = made["result"]["tasks"][0], made["baseline"]["tasks"][0]
    assert (result["matched"], result["predictions"], result["unannotated"]) == (0, 1, 1)
    assert (baseline["matched"], baseline["predictions"], baseline["unannotated"]) == (1, 1, 0)


def test_class_edits_reach_what_runs_wrote(client):
    project = _project(client, "Classes", images=1, classes=("car", "auto", "person"))
    boxes = [
        {"label": label, "bbox": [120 * i, 10, 100, 100]} for i, label in enumerate(("car", "auto", "person"))
    ]
    _predict(client, project, "i0.png", [{**box, "confidence": 0.9} for box in boxes])
    run = _runs(client, project)[0]["id"]
    assert client.put(
        f"/projects/{project}/images/i0.png/annotations", json={"annotations": boxes}
    ).is_success
    _tool(client, "rename_class", project=project, old="car", new="vehicle", confirm=True)
    _tool(client, "merge_classes", project=project, sources=["auto"], target="vehicle", confirm=True)
    task = _evaluate(client, project, run)
    assert (task["ground_truth"], task["predictions"], task["matched"]) == (3, 3, 3)
    _tool(client, "delete_class", project=project, name="person", delete_annotations=True, confirm=True)
    task = _evaluate(client, project, run)
    assert (task["ground_truth"], task["predictions"], task["matched"]) == (2, 2, 2)


def test_undoing_an_agent_takes_its_run_back(client):
    project = _project(client, "Undo", images=1)
    box = {"label": "car", "bbox": [10, 10, 100, 100]}
    _predict(client, project, "i0.png", [{**box, "confidence": 0.9}])
    first = _runs(client, project)[0]["id"]
    session = client.post("/agent/sessions", json={"project": project, "channel": "mcp"}).json()["id"]
    written = client.post(
        "/agent/tools/write_predictions",
        json={
            "arguments": {"project": project, "image": "i0.png", "predictions": [{**box, "confidence": 0.5}]}
        },
        headers={"X-VisioFirm-Agent-Session": session},
    )
    assert written.status_code == 200 and not written.json().get("isError"), written.text
    agent = next(item["id"] for item in _runs(client, project) if item["id"] != first)
    undone = client.post(f"/projects/{project}/agent-sessions/{session}/undo", json={}).json()
    assert undone["restored"], undone
    assert client.put(
        f"/projects/{project}/images/i0.png/annotations", json={"annotations": [box]}
    ).is_success
    assert _evaluate(client, project, first)["matched"] == 1
    assert _evaluate(client, project, agent)["predictions"] == 0


def test_keypoints_evaluation_uses_oks(client):
    project = _project(
        client,
        "EvalPose",
        setup="Multi-task",
        classes=(),
        images=1,
        tasks=[{"key": "pose", "type": "keypoints", "classes": ["person"]}],
    )
    points = [[10, 20, 2], [30, 40, 2], [50, 60, 2]]
    _annotate(
        client,
        project,
        "i0.png",
        [
            {"label": "person", "keypoints": points},
        ],
        task="pose",
    )
    _predict(
        client,
        project,
        "i0.png",
        [
            {"label": "person", "keypoints": points, "confidence": 0.9, "task": "pose"},
        ],
    )
    perfect_run = _runs(client, project)[0]
    perfect = client.post(f"/projects/{project}/runs/{perfect_run['id']}/evaluate", json={}).json()
    task = perfect["result"]["tasks"][0]
    assert task["task"] == "pose" and task["metric"] == "oks"
    assert (task["precision"], task["recall"], task["f1"]) == (1.0, 1.0, 1.0)
    assert task["map50"] == pytest.approx(1.0) and task["map50_95"] == pytest.approx(1.0)

    far = [[500, 500, 2], [520, 520, 2], [540, 540, 2]]
    _predict(
        client,
        project,
        "i0.png",
        [
            {"label": "person", "keypoints": far, "confidence": 0.9, "task": "pose"},
        ],
    )
    bad_run = _runs(client, project)[0]
    bad = client.post(f"/projects/{project}/runs/{bad_run['id']}/evaluate", json={}).json()
    task = bad["result"]["tasks"][0]
    assert task["metric"] == "oks"
    assert (task["matched"], task["precision"], task["recall"], task["map50"]) == (0, 0.0, 0.0, 0.0)


def test_ocr_evaluation_detection_cer_wer_and_languages(client):
    project = _project(client, "EvalOcr", setup="Text Recognition (OCR)", classes=(), images=2)
    _annotate(
        client,
        project,
        "i0.png",
        [
            {
                "label": "text",
                "bbox": [10, 10, 100, 20],
                "text": "HELLO WORLD",
                "text_meta": {
                    "language": "en",
                    "script": "printed",
                    "legibility": "legible",
                    "granularity": "line",
                },
            },
            {
                "label": "text",
                "bbox": [10, 40, 100, 20],
                "text": "BONJOUR",
                "text_meta": {
                    "language": "fr",
                    "script": "printed",
                    "legibility": "legible",
                    "granularity": "line",
                },
            },
        ],
    )
    _annotate(
        client,
        project,
        "i1.png",
        [
            {
                "label": "text",
                "bbox": [10, 10, 100, 20],
                "text": "MISSING",
                "text_meta": {
                    "language": "en",
                    "script": "printed",
                    "legibility": "legible",
                    "granularity": "line",
                },
            },
        ],
    )
    _predict(
        client,
        project,
        "i0.png",
        [
            {"label": "text", "bbox": [10, 10, 100, 20], "text": "HELLO WORD", "confidence": 0.9},
            {"label": "text", "bbox": [10, 40, 100, 20], "text": "BONJOUR", "confidence": 0.8},
            {"label": "text", "bbox": [300, 10, 50, 20], "text": "EXTRA", "confidence": 0.5},
        ],
    )
    run = _runs(client, project)[0]
    task = client.post(f"/projects/{project}/runs/{run['id']}/evaluate", json={}).json()["result"]["tasks"][0]
    assert task["metric"] == "ocr"
    ocr = task["ocr"]
    assert ocr["matched"] == 2
    assert ocr["detection_precision"] == pytest.approx(2 / 3, abs=1e-4)
    assert ocr["detection_recall"] == pytest.approx(2 / 3, abs=1e-4)
    assert ocr["detection_f1"] == pytest.approx(2 / 3, abs=1e-4)
    cer_hello = 1 / 11  # HELLO WORLD -> HELLO WORD: one deletion
    assert ocr["cer"] == pytest.approx((cer_hello + 0.0 + 1.0) / 3, abs=1e-4)
    assert ocr["wer"] == pytest.approx((0.5 + 0.0 + 1.0) / 3, abs=1e-4)
    languages = {item["language"]: item for item in ocr["languages"]}
    assert languages["fr"]["accuracy"] == 1.0 and languages["fr"]["cer"] == 0.0
    assert languages["en"]["ground_truth"] == 2 and languages["en"]["matched"] == 1
    assert languages["en"]["accuracy"] == 0.0
    assert languages["en"]["cer"] == pytest.approx((cer_hello + 1.0) / 2, abs=1e-4)
    assert languages["en"]["char_accuracy"] == pytest.approx(1 - (cer_hello + 1.0) / 2, abs=1e-4)
    assert languages["en"]["word_accuracy"] == pytest.approx(1 - (0.5 + 1.0) / 2, abs=1e-4)


# ------------------------------------------------------------------ uncertainty
def test_uncertainty_ordering_and_queue_next(client):
    project = _project(client, "Unc", images=4)
    _predict(client, project, "i1.png", [{"label": "car", "bbox": [0, 0, 10, 10], "confidence": 0.9}])
    _predict(
        client,
        project,
        "i2.png",
        [
            {"label": "car", "bbox": [0, 0, 10, 10], "confidence": 0.8},
            {"label": "person", "bbox": [20, 0, 10, 10], "confidence": 0.7},
        ],
    )
    _predict(client, project, "i3.png", [{"label": "car", "bbox": [0, 0, 10, 10], "confidence": 0.4}])
    run = _runs(client, project)[0]

    least = client.get(f"/projects/{project}/uncertainty", params={"order": "least_confident"}).json()
    assert [item["filename"] for item in least["items"]] == ["i0.png", "i3.png", "i2.png", "i1.png"]
    assert [item["max_confidence"] for item in least["items"]] == [None, 0.4, 0.8, 0.9]

    margin = client.get(f"/projects/{project}/uncertainty", params={"order": "margin"}).json()
    assert [item["filename"] for item in margin["items"]] == ["i0.png", "i2.png", "i3.png", "i1.png"]
    assert margin["items"][1]["margin"] == pytest.approx(0.1)
    assert margin["items"][3]["margin"] == pytest.approx(0.9)

    none_above = client.get(
        f"/projects/{project}/uncertainty",
        params={"order": "no_predictions_above", "threshold": 0.5},
    ).json()
    assert [item["filename"] for item in none_above["items"]] == ["i0.png", "i3.png"]
    assert all(item["above_threshold"] is False for item in none_above["items"])

    filtered = client.get(
        f"/projects/{project}/uncertainty",
        params={"order": "least_confident", "run_id": run["id"], "limit": 2},
    ).json()
    assert len(filtered["items"]) == 2
    assert client.get(f"/projects/{project}/uncertainty", params={"order": "bogus"}).status_code == 400

    tool = _tool(client, "uncertain_images", project=project, order="least_confident")
    assert [item["filename"] for item in tool["structuredContent"]["items"]][:2] == ["i0.png", "i3.png"]

    # The project's queue takes the chosen uncertainty order for Next task.
    first = client.post(f"/projects/{project}/queue/next", params={"order": "least_confident"}).json()
    assert first["image"]["image"] == "i0.png"
    # Approve i0 so it leaves the queue; the next least-confident image is i3.
    client.put(
        f"/projects/{project}/images/i0.png/annotations",
        json={"annotations": [{"label": "car", "bbox": [0, 0, 10, 10]}]},
    )
    second = client.post(
        f"/projects/{project}/queue/next",
        params={"order": "least_confident"},
    ).json()
    assert second["image"]["image"] == "i3.png"
    third = client.post(
        f"/projects/{project}/queue/next",
        params={"order": "no_predictions_above", "threshold": 0.5},
    ).json()
    assert third["image"]["image"] == "i3.png"
    tool_next = _tool(client, "next_task", project=project, order="least_confident", peek=True)
    assert tool_next["structuredContent"]["image"] is None


# ------------------------------------------------------------------ reveal setting
def test_reveal_on_demand_setting(client):
    project = _project(client, "Reveal", images=1)
    default = client.get(f"/projects/{project}/settings").json()["preannotation"]
    assert default == {"box_threshold": 0.2, "review_threshold": 0.4, "reveal": "always"}
    changed = client.patch(f"/projects/{project}/settings", json={"preannotation": {"reveal": "on_demand"}})
    assert changed.status_code == 200, changed.text
    assert changed.json()["preannotation"]["reveal"] == "on_demand"
    # A partial threshold update keeps the reveal choice.
    kept = client.patch(
        f"/projects/{project}/settings",
        json={"preannotation": {"box_threshold": 0.3, "review_threshold": 0.5}},
    ).json()
    assert kept["preannotation"]["reveal"] == "on_demand"
    assert kept["preannotation"]["box_threshold"] == 0.3
    # A reveal-only patch keeps custom thresholds too.
    reveal_back = client.patch(
        f"/projects/{project}/settings", json={"preannotation": {"reveal": "always"}}
    ).json()["preannotation"]
    assert reveal_back == {"box_threshold": 0.3, "review_threshold": 0.5, "reveal": "always"}
    assert (
        client.patch(
            f"/projects/{project}/settings", json={"preannotation": {"reveal": "sometimes"}}
        ).status_code
        == 422
    )
    client.patch(f"/projects/{project}/settings", json={"preannotation": {"reveal": "on_demand"}})
    assert client.get(f"/projects/{project}/settings").json()["preannotation"]["reveal"] == "on_demand"


# ------------------------------------------------------------------ columns run-aware
def test_prediction_column_is_run_aware(client):
    project = _project(client, "ColRun", images=2)
    _predict(client, project, "i0.png", [{"label": "car", "bbox": [0, 0, 10, 10], "confidence": 0.8}])
    run1 = _runs(client, project)[0]
    _predict(
        client,
        project,
        "i0.png",
        [{"label": "car", "bbox": [0, 0, 10, 10], "confidence": 0.3}],
        replace=False,
    )
    run2 = next(item for item in _runs(client, project) if item["id"] != run1["id"])
    _predict(
        client,
        project,
        "i1.png",
        [{"label": "car", "bbox": [0, 0, 10, 10], "confidence": 0.9}],
        run_id=run2["id"],
    )

    for column in (
        {"name": "All conf", "source": {"type": "prediction", "task": "box", "stat": "max_confidence"}},
        {
            "name": "Run one",
            "source": {"type": "prediction", "task": "box", "stat": "max_confidence", "run_id": run1["id"]},
        },
        {
            "name": "Run two mean",
            "source": {"type": "prediction", "task": "box", "stat": "mean_confidence", "run_id": run2["id"]},
        },
        {
            "name": "Run two count",
            "source": {"type": "prediction", "task": "box", "stat": "count", "run_id": run2["id"]},
        },
    ):
        response = client.post(f"/projects/{project}/columns", json=column)
        assert response.status_code == 201, response.text
    _wait_jobs(client)
    page = client.get(
        f"/projects/{project}/images/page",
        params={"columns": "all_conf,run_one,run_two_mean,run_two_count"},
    ).json()
    rows = {item["filename"]: item["columns"] for item in page["items"]}
    assert rows["i0.png"]["all_conf"]["num"] == pytest.approx(0.8)
    assert rows["i0.png"]["run_one"]["num"] == pytest.approx(0.8)
    assert rows["i0.png"]["run_two_mean"]["num"] == pytest.approx(0.3)
    assert rows["i0.png"]["run_two_count"]["num"] == 1.0
    assert rows["i1.png"]["all_conf"]["num"] == pytest.approx(0.9)
    assert rows["i1.png"]["run_one"]["num"] is None
    assert rows["i1.png"]["run_two_mean"]["num"] == pytest.approx(0.9)

    unknown = client.post(
        f"/projects/{project}/columns",
        json={"name": "Bad", "source": {"type": "prediction", "task": "box", "run_id": "missing"}},
    )
    assert unknown.status_code == 400
    # The schema document accepts a valid run_id and refuses an unknown one.
    doc = client.get(f"/projects/{project}/schema").json()
    doc["columns"][0]["source"]["run_id"] = "missing"
    rejected = client.put(f"/projects/{project}/schema", json={"document": doc})
    assert rejected.status_code == 400
    doc["columns"][0]["source"]["run_id"] = run1["id"]
    accepted = client.put(f"/projects/{project}/schema", json={"document": doc})
    assert accepted.status_code == 200, accepted.text
    _wait_jobs(client)


# ------------------------------------------------------------------ compare run picker
def test_compare_can_pick_a_prediction_run(client):
    project = _project(client, "CmpRun", images=1)
    _predict(
        client,
        project,
        "i0.png",
        [
            {"label": "car", "bbox": [0, 0, 50, 50], "confidence": 0.9},
        ],
    )
    run1 = _runs(client, project)[0]
    _predict(
        client,
        project,
        "i0.png",
        [
            {"label": "person", "bbox": [200, 0, 50, 50], "confidence": 0.8},
        ],
        replace=False,
    )
    run2 = next(item for item in _runs(client, project) if item["id"] != run1["id"])

    only1 = client.get(
        f"/projects/{project}/images/i0.png/compare", params={"ai": True, "run_id": run1["id"]}
    ).json()
    assert [p["key"] for p in only1["participants"]] == ["ai"]
    assert [obj["label"] for obj in only1["objects"]] == ["car"]
    only2 = client.get(
        f"/projects/{project}/images/i0.png/compare", params={"ai": True, "run_id": run2["id"]}
    ).json()
    assert [obj["label"] for obj in only2["objects"]] == ["person"]
    both = client.get(f"/projects/{project}/images/i0.png/compare", params={"ai": True}).json()
    assert sorted(obj["label"] for obj in both["objects"]) == ["car", "person"]
    assert (
        client.get(
            f"/projects/{project}/images/i0.png/compare", params={"ai": True, "run_id": "nope"}
        ).status_code
        == 404
    )


# ------------------------------------------------------------------ SDK
def test_sdk_and_async_sdk_runs_evaluation_and_uncertainty(live, tmp_path):
    import asyncio

    from visiofirm import Client
    from visiofirm.errors import VisioFirmError
    from visiofirm.sdk.aio import AsyncClient

    url, key = live
    vf = Client(url, api_key=key)
    folder = tmp_path / "pics"
    folder.mkdir()
    for index in range(3):
        Image.fromarray(np.full((32, 32, 3), 40 * index, dtype=np.uint8)).save(folder / f"s{index}.png")
    project = vf.create_project(_unique("SdkRun"), setup_type="Bounding Box", classes=["car"], files=[folder])
    project.save_annotations("s0.png", [{"label": "car", "bbox": [1, 1, 10, 10]}], mark_reviewed=False)
    project.save_predictions("s0.png", [{"label": "car", "bbox": [1, 1, 10, 10], "confidence": 0.9}])
    runs = project.runs()
    assert len(runs) == 1 and runs[0].kind == "manual" and runs[0].model == "manual"
    evaluated = runs[0].evaluate()
    assert evaluated.result.tasks[0].map50 == pytest.approx(1.0)
    assert evaluated.result.tasks[0].precision == 1.0
    loaded = project.run(runs[0].id)
    assert loaded.id == runs[0].id
    assert [item.id for item in project.evaluations()] == [evaluated.id]
    assert project.evaluation(evaluated.id).id == evaluated.id
    uncertain = project.uncertainty(order="least_confident")
    assert uncertain.items[0].filename == "s1.png"
    with pytest.raises(VisioFirmError):
        runs[0].evaluate(baseline_run_id=runs[0].id)
    with pytest.raises(VisioFirmError):
        project.uncertainty(order="bogus")
    save = project.save_predictions(
        "s1.png", [{"label": "car", "bbox": [1, 1, 10, 10], "confidence": 0.5}], run_id=runs[0].id
    )
    assert save.saved == 1
    assert project.run(runs[0].id).image_count == 2

    async def use_async() -> None:
        async with AsyncClient(url, api_key=key) as avf:
            aproject = await avf.project(project.name)
            aruns = await aproject.runs()
            assert [item.id for item in aruns] == [runs[0].id]
            arun = await aproject.run(runs[0].id)
            assert arun.model == "manual"
            aevaluation = await arun.evaluate()
            assert aevaluation.result.tasks[0].map50 == pytest.approx(1.0)
            assert (await aproject.evaluations())[0].id == aevaluation.id
            assert (await aproject.evaluation(aevaluation.id)).id == aevaluation.id
            assert (await aproject.uncertainty(order="margin")).order == "margin"

    asyncio.run(use_async())


def test_cli_runs_and_evaluate_commands(live, tmp_path, monkeypatch, capsys):
    import io

    import visiofirm.cli.remote as remote
    from visiofirm.cli import build_parser, main

    parser = build_parser()
    args = parser.parse_args(["runs", "--project", "P", "--json"])
    assert args.run is remote.model_runs
    args = parser.parse_args(["evaluate", "run-1", "--project", "P", "--baseline", "run-2", "--iou", "0.6"])
    assert args.run is remote.evaluate and args.baseline == "run-2" and args.iou == 0.6
    args = parser.parse_args(["queue", "--next", "--order", "margin", "--threshold", "0.4", "--project", "P"])
    assert args.order == "margin" and args.threshold == 0.4

    url, key = live
    monkeypatch.setenv("VISIOFIRM_URL", url)
    monkeypatch.setenv("VISIOFIRM_API_KEY", key)
    from visiofirm import Client

    vf = Client(url, api_key=key)
    folder = tmp_path / "cli-pics"
    folder.mkdir()
    Image.fromarray(np.full((32, 32, 3), 80, dtype=np.uint8)).save(folder / "c0.png")
    project = vf.create_project(_unique("CliRun"), setup_type="Bounding Box", classes=["car"], files=[folder])
    project.save_annotations("c0.png", [{"label": "car", "bbox": [1, 1, 10, 10]}], mark_reviewed=False)
    project.save_predictions("c0.png", [{"label": "car", "bbox": [1, 1, 10, 10], "confidence": 0.9}])
    run_id = project.runs()[0].id
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main(["runs", "--project", project.name, "--json"]) == 0
    assert run_id in capsys.readouterr().out
    assert main(["evaluate", run_id, "--project", project.name, "--json"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["result"]["tasks"][0]["map50"] == pytest.approx(1.0)
    assert main(["evaluate", run_id, "--project", project.name]) == 0
