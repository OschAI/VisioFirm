"""A run evaluated against what people approved: boxes, keypoints and OCR."""

from __future__ import annotations

import model_loop_fixtures
import pytest
from model_loop_fixtures import _annotate, _evaluate, _predict, _project, _runs, _tool

client = model_loop_fixtures.client


# ------------------------------------------------------------------ evaluation
@pytest.fixture
def box_evaluated(client) -> tuple[str, dict, dict, dict]:
    """Two runs over three pictures, the first evaluated with the second as its baseline."""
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
    return project, run1, run2, made.json()


def test_box_evaluation_metrics_and_confusion(box_evaluated):
    _project_name, run1, run2, evaluation = box_evaluated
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


def test_box_evaluation_measures_the_baseline_beside_the_run(box_evaluated):
    evaluation = box_evaluated[3]
    baseline = evaluation["baseline"]["tasks"][0]
    assert evaluation["result"]["tasks"][0]["without_predictions"] == 0
    assert baseline["without_predictions"] == 1
    assert (baseline["ground_truth"], baseline["predictions"], baseline["matched"]) == (3, 1, 1)
    assert baseline["precision"] == 1.0 and baseline["recall"] == pytest.approx(1 / 3, abs=1e-4)
    assert baseline["map50"] == pytest.approx(0.25)
    baseline_classes = {item["label"]: item for item in baseline["classes"]}
    assert baseline_classes["person"]["ap"] == 0.0
    assert baseline_classes["person"]["precision"] is None


def test_an_evaluation_is_stored_and_listed(client, box_evaluated):
    project, run1, _run2, evaluation = box_evaluated
    # Stored and listed.
    stored = client.get(f"/projects/{project}/evaluations/{evaluation['id']}")
    assert stored.status_code == 200 and stored.json()["result"] == evaluation["result"]
    listed = client.get(f"/projects/{project}/evaluations", params={"run_id": run1["id"]}).json()
    assert [item["id"] for item in listed] == [evaluation["id"]]


def test_a_confidence_floor_drops_the_low_predictions(client, box_evaluated):
    project, run1, _run2, _evaluation = box_evaluated
    # Confidence floor drops low-confidence predictions everywhere.
    high = client.post(
        f"/projects/{project}/runs/{run1['id']}/evaluate",
        json={"confidence_threshold": 0.6},
    ).json()["result"]["tasks"][0]
    assert (high["ground_truth"], high["predictions"], high["matched"]) == (3, 3, 2)
    assert high["precision"] == pytest.approx(2 / 3, abs=1e-3)
    assert high["confusion"]["matrix"] == [[1, 1, 0], [0, 1, 0], [0, 0, 0]]


def test_an_evaluation_of_what_is_not_there_is_refused(client, box_evaluated):
    project, run1, _run2, _evaluation = box_evaluated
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


def test_agent_tools_list_and_evaluate_runs(client, box_evaluated):
    project, run1, _run2, _evaluation = box_evaluated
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
