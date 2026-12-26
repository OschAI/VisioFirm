"""Prediction runs: what writes them, and what later edits and undo do to what they wrote."""

from __future__ import annotations

import uuid
from typing import Any

import model_loop_fixtures
import numpy as np
from fake_models import FakeReader, read_with
from model_loop_fixtures import _evaluate, _predict, _project, _runs, _tool, _unique
from PIL import Image

client = model_loop_fixtures.client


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
    from visiofirm.services.imports.project import import_annotations

    # Import: human annotations carry an import run with counts.
    root = tmp_path / f"Imp-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        root, name="Import", setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    repo.classes.add(["car"])
    repo.images_dir.mkdir(parents=True, exist_ok=True)
    image = repo.images_dir / "im0.png"
    Image.fromarray(np.zeros((120, 160, 3), dtype=np.uint8)).save(image)
    repo.images.add([(str(image.resolve()), 160, 120)])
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
    assert repo.annotations.of_image(repo.images.all()[0].image_id)[0].run_id == run.id

    # OCR pre-annotation: run kind "preannotate" with the engine and parameters.
    from visiofirm.inference.ocr.reading import TextBox
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services.jobs import Job, JobHandle
    from visiofirm.services.preannotate.running import run_preannotation

    class FakeOcr(FakeReader):
        def read(self, image: Image.Image, *, languages: Any, granularity: str) -> list[TextBox]:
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

    read_with(monkeypatch, FakeOcr())
    ocr_project = _project(client, "OcrRun", setup="Text Recognition (OCR)", classes=(), images=2)

    from visiofirm.accounts.access import project_root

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
    from visiofirm.services.preannotate.choosing import choose

    pose = choose(PreannotateRequest(mode="custom-model", model="tiny"), get_type("keypoints"))
    assert pose.weights == pose.model == "yolo26n-pose.pt" and pose.origin == "model:yolo26n-pose.pt"


def test_tracking_records_a_run(tmp_path):
    import cv2
    from conftest import ensure_organisation

    from visiofirm.db.repository import ProjectRepository
    from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
    from visiofirm.inference.tracking.methods import TrackSettings
    from visiofirm.services import runs
    from visiofirm.services.tracking.running import run_tracking

    repo = ProjectRepository.create(
        tmp_path / f"Track-{uuid.uuid4().hex[:8]}",
        name="Track",
        setup_type=SetupType.VIDEO_DETECTION,
        org_id=ensure_organisation(),
    )
    repo.classes.add(["car"])
    repo.videos_dir.mkdir(parents=True, exist_ok=True)
    path = repo.videos_dir / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48))
    for index in range(5):
        writer.write(np.full((48, 64, 3), 40 + index * 20, dtype=np.uint8))
    writer.release()
    video_id = repo.videos.add(VideoRecord(0, str(path.resolve()), "clip.mp4", 0.5, 10.0, 5, 64, 48))
    repo.videos.register_frames(video_id, target_fps=10.0)
    video = repo.videos.get(video_id)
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
    rows = [a for group in repo.videos.annotations(video_id).values() for a in group if a.is_prediction]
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
