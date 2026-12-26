"""Poses with joints that nobody labelled: in a run's evaluation, and between two people."""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from evaluating import Row, measured

from visiofirm.annotypes.coordinates import derived_bbox
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.services.agreement import f1, iou

Joint = tuple[float, float, int]
CORNERS: list[Joint] = [(100, 100, 2), (200, 100, 2), (100, 200, 1), (200, 200, 2)]


def _pose(points: Sequence[Joint], confidence: float | None = None) -> Row:
    placed = {"x": 100.0, "y": 100.0, "width": 100.0, "height": 100.0}
    said = {} if confidence is None else {"confidence": confidence}
    return {
        "kind": "keypoints",
        "label": "person",
        "geometry": json.dumps({"points": points}),
        **placed,
        **said,
    }


def _drawn(points: Sequence[Joint]) -> Annotation:
    return Annotation(
        label="person",
        kind=AnnotationKind.KEYPOINTS,
        box=BBox(100, 100, 100, 100),
        geometry=json.dumps({"points": points}),
    )


def test_a_joint_that_the_truth_leaves_out_does_not_count(tmp_path: Path) -> None:
    truth = [CORNERS[0], CORNERS[1], (0, 0, 0), (0, 0, 0)]
    found = measured(tmp_path, [[_pose(truth), _pose(CORNERS, 0.9)]], kind="keypoints")
    assert (found.matched, found.map50, found.map50_95) == (1, 1.0, 1.0)


def test_a_joint_that_the_prediction_misses_counts_against_it(tmp_path: Path) -> None:
    said = [CORNERS[0], (0, 0, 0), (0, 0, 0), (0, 0, 0)]
    found = measured(tmp_path, [[_pose(CORNERS), _pose(said, 0.9)]], kind="keypoints")
    assert (found.matched, found.map50) == (0, 0.0)


def test_a_pose_without_a_labelled_joint_is_not_to_be_found(tmp_path: Path) -> None:
    """Nor is what a run says of it wrong; what it says elsewhere is."""
    nowhere: list[Joint] = [(0, 0, 0)] * 4
    far: list[Joint] = [(x + 1000, y + 1000, v) for x, y, v in CORNERS]
    rows = [_pose(nowhere), _pose(CORNERS, 0.9), _pose(far, 0.8)]
    found = measured(tmp_path, [rows, [_pose(CORNERS), _pose(CORNERS, 0.7)]], kind="keypoints")
    assert (found.ground_truth, found.predictions, found.matched) == (1, 2, 1)
    assert found.confusion.matrix == [[1, 0], [1, 0]]
    assert found.map50 == 0.5  # the one that is far off is surer than the one that is right
    assert [(item.tp, item.fp, item.fn) for item in found.items] == [(0, 1, 0), (1, 0, 0)]


def test_a_prediction_is_of_a_labelled_pose_before_one_without_joints(tmp_path: Path) -> None:
    rows = [_pose([(0, 0, 0)] * 4), _pose(CORNERS), _pose(CORNERS, 0.9)]
    found = measured(tmp_path, [rows], kind="keypoints")
    assert (found.ground_truth, found.predictions, found.matched, found.map50) == (1, 1, 1, 1.0)


def test_two_people_are_compared_on_the_joints_that_both_labelled() -> None:
    one = _drawn([CORNERS[0], CORNERS[1], (0, 0, 0), CORNERS[3]])
    other = _drawn([CORNERS[0], CORNERS[1], CORNERS[2], (0, 0, 0)])
    assert iou(one, other) == iou(other, one) == pytest.approx(1.0)
    assert f1([one], [other]) == 1.0


def test_two_poses_without_a_joint_in_common_are_not_the_same() -> None:
    left, right = _drawn([CORNERS[0], (0, 0, 0)]), _drawn([(0, 0, 0), CORNERS[1]])
    assert iou(left, right) == 0.0
    assert iou(_drawn([(0, 0, 0)]), _drawn([(0, 0, 0)])) == 0.0


def _boxed(points: Sequence[Joint]) -> Annotation:
    """As a person draws it: the box is around the labelled joints."""
    return replace(_drawn(points), box=derived_bbox([joint for joint in points if joint[2] > 0]))


def test_two_people_whose_boxes_differ_agree_in_either_order() -> None:
    ann = _boxed([(100, 100, 2), (160, 100, 2), (100, 250, 2), (160, 250, 2)])
    ben = _boxed([(106, 100, 2), (164, 101, 2), (0, 0, 0), (0, 0, 0)])
    assert iou(ann, ben) == iou(ben, ann) == pytest.approx(0.75, abs=0.01)
    assert f1([ann], [ben]) == f1([ben], [ann]) == 1.0


@pytest.mark.parametrize("seed", range(200))
def test_the_order_of_two_people_never_matters(seed: int) -> None:
    dice = random.Random(seed)
    left, right = (
        _boxed(
            [
                (x + dice.gauss(0, 12), y + dice.gauss(0, 12), 2) if dice.random() < 0.7 else (0, 0, 0)
                for x, y, _ in CORNERS[:-1]
            ]
            + [CORNERS[-1]]
        )
        for _ in range(2)
    )
    assert iou(left, right) == pytest.approx(iou(right, left))


def test_poses_with_few_joints_in_common_do_not_match() -> None:
    """They have to share half of the joints of the one that has fewer."""
    six = _drawn([(100 + 10 * n, 100, 2) for n in range(6)] + [(0, 0, 0)] * 3)
    one_in_common = _drawn([(100, 100, 2)] + [(0, 0, 0)] * 5 + [(100, 200, 2)] * 2)
    half_in_common = _drawn([(100, 100, 2)] + [(0, 0, 0)] * 5 + [(100, 200, 2)] + [(0, 0, 0)] * 2)
    assert iou(six, one_in_common) == iou(one_in_common, six) == 0.0
    assert iou(six, half_in_common) == iou(half_in_common, six) == pytest.approx(1.0)
