"""What the runs are used for: uncertainty order, reveal setting, run-aware columns, Compare, SDK and CLI."""

from __future__ import annotations

import json
import uuid

import model_loop_fixtures
import numpy as np
import pytest
from live_server import serving
from model_loop_fixtures import _predict, _project, _runs, _tool, _unique, _wait_jobs
from PIL import Image

client = model_loop_fixtures.client


@pytest.fixture(scope="module")
def live(cache_dir):
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"w9sdk{uuid.uuid4().hex[:6]}"
    create_user("Sdk", "Loop", username, f"{username}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with serving(visiofirm.create_app()) as url:
        yield url, key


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
    from visiofirm.sdk import AsyncClient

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

    from visiofirm.cli import command_line, main, runs

    parser = command_line.build_parser()
    args = parser.parse_args(["runs", "--project", "P", "--json"])
    assert args.run is runs.model_runs
    args = parser.parse_args(["evaluate", "run-1", "--project", "P", "--baseline", "run-2", "--iou", "0.6"])
    assert args.run is runs.evaluate and args.baseline == "run-2" and args.iou == 0.6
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
