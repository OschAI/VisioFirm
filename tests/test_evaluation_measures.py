"""The measures of a run by hand for small cases, and beside those of pycocotools for a larger one."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest
from evaluating import Row, measured, project_with
from in_between import between
from sqlalchemy import delete

from visiofirm.db.engine import transaction
from visiofirm.db.runs import NewRun, add_run
from visiofirm.db.tables import annotation
from visiofirm.schemas.runs import EvaluationRequest
from visiofirm.services.evaluation.stored import evaluate_and_store


def _box(label: str, x: float, y: float, w: float, h: float, confidence: float | None = None) -> Row:
    said = {} if confidence is None else {"confidence": confidence}
    return {"kind": "rect", "label": label, "x": x, "y": y, "width": w, "height": h, **said}


# --------------------------------------------------------------------- by hand
def test_the_most_confident_of_two_on_one_object_is_the_one_that_counts(tmp_path: Path) -> None:
    """IoU 0.6 at 0.9 confidence, 0.9 at 0.3: found at the first look, then one too many."""
    rows = [_box("car", 0, 0, 100, 10), _box("car", 0, 0, 60, 10, 0.9), _box("car", 0, 0, 90, 10, 0.3)]
    found = measured(tmp_path, [rows])
    assert (found.matched, found.precision, found.recall, found.f1) == (1, 0.5, 1.0, 0.6667)
    # From 0.5 to 0.6 the first is right: 1. From 0.65 to 0.9 only the second, one of two: a half.
    assert (found.classes[0].ap50, found.map50, found.map50_95) == (1.0, 1.0, 0.6)


def test_two_near_misses_do_not_stand_in_the_way_of_a_match(tmp_path: Path) -> None:
    """The overlaps are 0.6 and, across, 0.49 twice, which together are more but neither enough."""
    drawn = [_box("car", 0, 0, 100, 10), _box("car", 59, 0, 100, 10)]
    found = measured(
        tmp_path, [[*drawn, _box("car", 25, 0, 100, 10, 0.9), _box("car", -34, 0, 100, 10, 0.8)]]
    )
    assert (found.matched, found.ground_truth, found.predictions) == (1, 2, 2)
    assert found.confusion.matrix == [[1, 1], [1, 0]]
    assert found.items[0].model_dump(include={"tp", "fp", "fn"}) == {"tp": 1, "fp": 1, "fn": 1}


def test_average_precision_is_the_area_under_the_curve(tmp_path: Path) -> None:
    """Three cars; found, wrong, found: precision 1 up to a third, then 2/3 up to two thirds."""
    drawn = [_box("car", x, 0, 10, 10) for x in (0, 100, 200)]
    said = [
        _box("car", 0, 0, 10, 10, 0.9),
        _box("car", 400, 0, 10, 10, 0.8),
        _box("car", 100, 0, 10, 10, 0.7),
    ]
    found = measured(tmp_path, [[*drawn, *said]])
    assert found.classes[0].ap == pytest.approx(1 / 3 + 2 / 9, abs=1e-4)
    assert (found.precision, found.recall, found.f1) == (0.6667, 0.6667, 0.6667)
    assert measured(tmp_path, [[*drawn, *said]], confidence_threshold=0.85).classes[0].ap == 0.3333


def test_there_is_no_average_precision_where_there_is_nothing_to_find(tmp_path: Path) -> None:
    drawn = _box("car", 0, 0, 10, 10)
    found = measured(tmp_path, [[drawn, {**drawn, "confidence": 0.9}, _box("bus", 50, 0, 10, 10, 0.8)]])
    assert [(one.label, one.ap, one.ap50) for one in found.classes] == [
        ("bus", None, None),
        ("car", 1.0, 1.0),
    ]
    assert (found.map50, found.map50_95) == (1.0, 1.0)
    said = {"label": "a", "frame": 5, "values": "{}", "schema_version": 1, "confidence": 0.9}
    nothing = measured(tmp_path, [[said]], kind="event")
    assert (nothing.predictions, nothing.map50, nothing.map50_95, nothing.recall) == (1, None, None, None)


def test_a_pose_is_as_near_as_its_joints(tmp_path: Path) -> None:
    """Each joint 10 pixels off in a box of 100 by 100: exp(-100 / (2 * 10000 * 0.1 ** 2))."""

    def pose(by: float, **said: object) -> Row:
        points = [[0.0 + by, 0.0, 2], [100.0 + by, 0.0, 2], [0.0 + by, 100.0, 2]]
        placed = {"x": by, "y": 0.0, "width": 100.0, "height": 100.0}
        return {
            "kind": "keypoints",
            "label": "a",
            "geometry": json.dumps({"points": points}),
            **placed,
            **said,
        }

    assert math.exp(-0.5) == pytest.approx(0.6065, abs=1e-4)
    found = measured(tmp_path, [[pose(0), pose(10, confidence=0.9)]], kind="keypoints")
    assert (found.metric, found.map50, found.map50_95) == ("oks", 1.0, 0.3)  # 0.5, 0.55 and 0.6 of ten


def test_a_segment_is_matched_by_the_time_they_share(tmp_path: Path) -> None:
    """20 to 80 against 0 to 80: three quarters, enough for 0.5 up to 0.75."""
    drawn = {"label": "a", "frame": 0, "end_frame": 80, "values": "{}", "schema_version": 1}
    found = measured(tmp_path, [[drawn, {**drawn, "frame": 20, "confidence": 0.9}]], kind="segment")
    assert (found.metric, found.map50, found.map50_95) == ("temporal_iou", 1.0, 0.6)


def test_an_event_is_matched_in_its_frame(tmp_path: Path) -> None:
    drawn = {"label": "a", "frame": 5, "values": "{}", "schema_version": 1}
    said = [{**drawn, "confidence": 0.9}, {**drawn, "frame": 6, "confidence": 0.8}]
    found = measured(tmp_path, [[drawn, *said]], kind="event")
    assert (found.metric, found.precision, found.recall, found.map50) == ("time", 0.5, 1.0, 1.0)


def test_the_classes_of_images(tmp_path: Path) -> None:
    """Right, one of two, and wrong."""

    def says(label: str, confidence: float | None = None) -> Row:
        return {"kind": "classification", "label": label} | (
            {} if confidence is None else {"confidence": confidence}
        )

    images = [
        [says("cat"), says("cat", 0.9)],
        [says("cat"), says("dog"), says("dog", 0.8)],
        [says("dog"), says("cat", 0.95), says("cat", 0.5)],
    ]
    found = measured(tmp_path, images, kind="classification")
    assert (found.accuracy, found.ground_truth, found.predictions, found.matched) == (0.3333, 4, 3, 2)
    assert (found.precision, found.recall, found.f1) == (0.6667, 0.5, 0.5714)
    cat, dog = found.classes
    assert (cat.tp, cat.fp, cat.fn, cat.ap) == (1, 1, 1, 0.25)  # the wrong one is the surest: 1/2 at 1/2
    assert (dog.tp, dog.fp, dog.fn, dog.ap) == (1, 0, 1, 0.5)
    assert found.confusion.labels == ["cat", "dog", "background"]
    assert found.confusion.matrix == [[1, 1, 0], [1, 1, 0], [0, 0, 0]]


def test_an_image_is_confused_with_its_surest_class(tmp_path: Path) -> None:
    rows = [{"kind": "classification", "label": "dog"}]
    rows += [
        {"kind": "classification", "label": label, "confidence": sure}
        for label, sure in (("cat", 0.3), ("dog", 0.8))
    ]
    found = measured(tmp_path, [rows], kind="classification")
    assert found.confusion.matrix == [[0, 0, 0], [0, 1, 0], [0, 0, 0]]


# ------------------------------------------------------------ and pycocotools
def _seeded() -> list[list[Row]]:
    """20 images: of each object perhaps a prediction some pixels off, a second one, or one of another class."""
    chance = random.Random(24)

    def between(low: int, high: int) -> int:
        return low + int(chance.random() * (high - low))

    images = []
    for _ in range(20):
        rows = []
        for _ in range(between(1, 7)):
            label, x, y = ("bus", "car", "van")[between(0, 3)], between(0, 400), between(0, 300)
            w, h = between(30, 150), between(30, 150)
            rows.append(_box(label, x, y, w, h))
            for likely in (0.85, 0.3):
                if chance.random() < likely:
                    said = label if chance.random() < 0.9 else "car"
                    dx, dy, dw, dh = (between(-12, 13) for _ in range(4))
                    rows.append(_box(said, x + dx, y + dy, w + dw, h + dh, between(5, 100) / 100))
        rows += [
            _box("van", between(0, 400), between(0, 300), 40, 40, between(5, 60) / 100) for _ in range(2)
        ]
        images.append(rows)
    return images


# pycocotools 2.0.11, COCOeval with iouType "bbox" on the same boxes, for every area: AP50 of each class,
# and the mean for 0.5 and for 0.5 to 0.95. It reads the precision at 101 recalls where the evaluation takes
# the area under the whole curve.
COCO = {"bus": 0.7014, "car": 0.4105, "van": 0.526, "map50": 0.546, "map50_95": 0.2621}


def test_the_figures_are_those_of_pycocotools(tmp_path: Path) -> None:
    found = measured(tmp_path, _seeded())
    ours = {one.label: one.ap50 for one in found.classes} | {"map50": found.map50, "map50_95": found.map50_95}
    assert ours == pytest.approx(COCO, abs=0.005)


def test_a_threshold_a_hair_off_one_of_coco_has_its_average_precision(tmp_path: Path) -> None:
    rows = [_box("car", 0, 0, 100, 10), _box("car", 0, 0, 90, 10, 0.9)]
    assert measured(tmp_path, [rows], iou_threshold=0.6000000001).classes[0].ap == 1.0


def test_a_run_and_its_baseline_are_measured_against_the_same_annotations(tmp_path: Path) -> None:
    drawn = _box("car", 0, 0, 100, 10)
    repo, _, run = project_with(tmp_path, [[drawn, {**drawn, "confidence": 0.9}]])
    with transaction() as conn:
        baseline = add_run(conn, repo.project_scope, NewRun(kind="manual"))

    def clear() -> None:
        with transaction() as conn:
            conn.execute(delete(annotation))

    made, _ = between(
        lambda: evaluate_and_store(repo, run, EvaluationRequest(baseline_run_id=baseline), user_id=None),
        "FROM run_prediction",
        clear,
    )
    assert made.baseline is not None
    assert [one.tasks[0].ground_truth for one in (made.result, made.baseline)] == [1, 1]


@pytest.mark.parametrize("kind", ["box", "event"])
def test_what_the_run_says_nothing_about_is_counted(tmp_path: Path, kind: str) -> None:
    """At any confidence asked for: a suggestion below it shows that the run went over the image."""
    if kind == "event":
        drawn: Row = {"label": "a", "frame": 5, "values": "{}", "schema_version": 1}
        assert measured(tmp_path, [[drawn]], kind=kind).without_predictions == 1
    else:
        drawn = _box("car", 0, 0, 50, 10)
    said = {**drawn, "confidence": 0.4}
    seen = [[drawn, said]] if kind == "event" else [[drawn, said], [drawn], []]
    found = measured(tmp_path, seen, kind=kind, confidence_threshold=0.6)
    assert (found.recall, found.without_predictions) == (0.0, 0 if kind == "event" else 1)
